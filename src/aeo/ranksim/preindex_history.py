"""Observed movement on repeated, comparable private Google organic captures."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from aeo.crawl.urls import domain_of, normalize_url
from aeo.ranksim.project import GoogleSnapshot, _pull_order, _read_json

MAX_PULLS = 24
WINDOW = timedelta(days=30)


def _request_context(entry):
    response_fields = {"search_information", "searchInformation"}
    return {k: v for k, v in entry.surface.get("context", {}).items() if k not in response_fields}


def _reading(entry):
    if entry.error or not entry.surface or entry.provider not in {"serper", "serpapi", "dataforseo"}:
        return None
    if "synthetic" in entry.source.lower() or "copied from project" in entry.source.lower():
        return None
    raw = entry.surface.get("organic")
    ctx = _request_context(entry)
    depth = ctx.get("num", ctx.get("depth"))
    if not isinstance(raw, list) or not str(depth).isdigit() or not 1 <= int(depth) <= 100:
        return None
    if not entry.location or not entry.language or str(ctx.get("page", 1)) != "1" or str(ctx.get("start", 0)) != "0":
        return None
    try:
        stamp = entry.pulled_at or ""
        time = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if len(stamp) == 10:
            time = time.replace(tzinfo=timezone.utc)
        if time.tzinfo is None:
            return None
        time = time.astimezone(timezone.utc)
    except ValueError:
        return None
    depth = int(depth)
    rows = [r for r in entry.results if 1 <= r.position <= depth]
    positions = {}
    for row in rows:
        key = normalize_url(row.url, keep_trailing_slash=True)
        positions[key] = min(positions.get(key, row.position), row.position)
    complete = (len(raw) == len(rows) == len(positions) == depth
                and {r.position for r in rows} == set(range(1, depth + 1)))
    # The entire recorded request matters: same provider, language, location,
    # device (including the provider default), pagination and filters.
    scope = (entry.provider, entry.search, entry.location, entry.language,
             entry.surface.get("position_basis"), json.dumps(ctx, sort_keys=True))
    # Only full stored evidence can identify an indistinguishable manually
    # dated import. The same organic ranks can genuinely recur on a later pull.
    evidence = {k: v for k, v in entry.surface.items() if k != "capture_time_basis"}
    fingerprint = hashlib.sha256(json.dumps(evidence, sort_keys=True).encode()).digest()
    return time, scope, fingerprint, positions, complete, depth


def capture_histories(project, current, *, private):
    """Return only searches having two distinct compatible readings within the window."""
    if not private or current is None:
        return {}
    anchors = {e.search: info for e in current.searches if (info := _reading(e)) is not None}
    if not anchors:
        return {}
    pulls = project.dir / "pulls"
    upper = _pull_order(pulls / current.pull_id)
    recent = sorted((d for d in pulls.iterdir() if d.is_dir() and _pull_order(d) <= upper),
                    key=_pull_order, reverse=True)[:MAX_PULLS]
    if len(recent) < 2:
        return {}

    candidates = defaultdict(list)
    for folder in reversed(recent):
        snapshot = current
        if folder.name != current.pull_id:
            data = _read_json(folder / "google.json")
            if not data or data.get("kind") not in {"import", "api"}:
                continue
            snapshot = GoogleSnapshot.from_dict(data)
        if snapshot.kind not in {"import", "api"}:
            continue
        for entry in snapshot.searches:
            anchor = anchors.get(entry.search)
            if anchor is None:
                continue
            info = _reading(entry)
            if info is None:
                continue
            time, scope, fingerprint, positions, complete, depth = info
            if scope != anchor[1] or not anchor[0] - WINDOW <= time <= anchor[0]:
                continue
            basis = entry.surface.get("capture_time_basis")
            independently_dated = basis in {"provider", "archive_start", "live_request"}
            if basis is None:  # older native API snapshots predate time-basis recording
                independently_dated = snapshot.kind == "api" and not entry.source.lower().startswith("imported")
            candidates[entry.search].append((time, entry.pulled_at, positions, complete, fingerprint, independently_dated))

    histories = {}
    current_entries = current.by_search()
    for query, readings in candidates.items():
        trusted = {fp for _, _, _, _, fp, native_time in readings if native_time}
        manual_fingerprints = set()
        instants = set()
        dates = set()
        date_only = set()
        captures = []
        identities = set()
        for time, stamp, positions, complete, fp, native_time in readings:
            if not native_time:
                if fp in trusted or fp in manual_fingerprints:
                    continue
                manual_fingerprints.add(fp)
            day = time.date()
            if time in instants or day in date_only or (len(stamp) == 10 and day in dates):
                continue
            captures.append((time, stamp, positions, complete))
            identities.add((time, fp))
            instants.add(time)
            dates.add(day)
            if len(stamp) == 10:
                date_only.add(day)
        # A copied anchor must match an included observation, with its original time and evidence.
        if len(captures) < 2 or (anchors[query][0], anchors[query][2]) not in identities:
            continue
        captures.sort(key=lambda reading: reading[0])
        urls = sorted({url for _, _, positions, _ in captures for url in positions})
        rows = []
        for url in urls:
            observations = []
            for _, stamp, positions, complete in captures:
                position = positions.get(url)
                status = "seen" if position is not None else "absent" if complete else "unknown"
                observations.append({"captured_at": stamp, "status": status, "position": position})
            ranks = [obs["position"] for obs in observations if obs["position"] is not None]
            rows.append({"url": url, "domain": domain_of(url), "seen": len(ranks),
                         "absent": sum(obs["status"] == "absent" for obs in observations),
                         "unknown": sum(obs["status"] == "unknown" for obs in observations),
                         "low": min(ranks), "high": max(ranks),
                         "positions": [obs["position"] for obs in observations], "observations": observations})
        histories[query] = {
            "provider": current_entries[query].provider, "context": _request_context(current_entries[query]),
            "depth": anchors[query][-1], "capture_count": len(captures), "first_seen_at": captures[0][1],
            "last_seen_at": captures[-1][1], "captured_at": [stamp for _, stamp, _, _ in captures], "rows": rows,
            "note": "Observed positions on matching first-page requests within 30 days, scanning the latest 24 pulls. "
                    "Absent means a complete requested-depth capture omitted the URL. Incomplete captures leave it unknown. "
                    "Independently dated identical observations count. Indistinguishable manually dated copies count once. "
                    "The observations do not identify the cause of a change.",
        }
    return histories
