"""Import observed Google result surfaces without fetching any URLs.

A project keeps one surface per query per pull. An omitted provider field means
unavailable, while an explicit empty list records an empty response section.
Uploaded captures retain import provenance. Their text is untrusted data.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from datetime import date, datetime, timezone
from urllib.parse import unquote_plus

from aeo.crawl.urls import domain_of, normalize_url
from aeo.ranksim import project as pr
from aeo.ranksim import workspace as ws
from aeo.ranksim.tester import _history_lock

_CONTEXT_FIELDS = {
    "q", "query", "keyword", "engine", "se", "se_type", "type", "gl", "hl", "location", "device",
    "num", "page", "start", "uule", "google_domain", "domain", "safe", "tbs", "tbm", "depth",
    "location_code", "location_name", "location_coordinate", "language_code", "language_name", "os", "se_domain",
}
_METADATA = {
    "searchParameters", "search_parameters", "search_metadata", "search_information", "searchInformation", "credits",
    "organic", "organic_results", "synthetic", "is_google", "label", "source", "provider",
    "error", "errors", "message", "statusCode", "captured_at", "pulled_at", "api_key", "headers",
}
_SECRET_KEYS = {"apikey", "xapikey", "authorization", "headers", "cookie", "password", "login", "token", "accesstoken"}

_AUTH_PARAMS = _SECRET_KEYS | {"auth", "authtoken", "refreshtoken", "signature", "xamzcredential", "xamzsignature", "clientsecret"}
_URL_PARAMETER = re.compile(r"([?&#])([^=?&#]+)=([^&#]*)")


def _redact_parameter(match):
    separator, name, _ = match.groups()
    normalized = unquote_plus(name).lower().replace("-", "").replace("_", "")
    if normalized in _AUTH_PARAMS:
        return f"{separator}{name}=REDACTED"
    return match.group(0)


def surface_for_search(entry: pr.SearchResults | None) -> dict:
    """Return stored provider evidence; legacy snapshots have no captured surface."""
    surface = entry.surface if entry else None
    if surface is None:
        return {"available": False, "context": {}, "panels": {}, "organic": None}
    return {**surface, "available": True}


def _clip_credentials(value):
    if isinstance(value, dict):
        return {
            key: _clip_credentials(item) for key, item in value.items()
            if key.lower().replace("-", "").replace("_", "") not in _SECRET_KEYS
        }
    if isinstance(value, list):
        return [_clip_credentials(item) for item in value]
    if isinstance(value, str) and value.lower().startswith(("https://", "http://", "//", "/")):
        return _URL_PARAMETER.sub(_redact_parameter, value)
    if isinstance(value, float) and not math.isfinite(value):
        raise pr.ProjectError("Capture fields must contain valid JSON numbers.")
    return value


def _context(params):
    if not isinstance(params, dict):
        raise pr.ProjectError("Search parameters must be an object.")
    return {
        key: _clip_credentials(value) for key, value in params.items()
        if key in _CONTEXT_FIELDS and isinstance(value, (str, int, float, bool))
    }


def _timestamp(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise pr.ProjectError("Capture time must be an ISO date or a timestamp with a time zone.")
    try:
        if len(value) == 10:
            day = date.fromisoformat(value)
            if day <= datetime.now(timezone.utc).date():
                return value
        else:
            stamp = datetime.fromisoformat(value.replace(" UTC", "+00:00"))
            if stamp.tzinfo and stamp <= datetime.now(timezone.utc):
                return stamp.isoformat()
    except ValueError:
        pass
    raise pr.ProjectError("Use a capture date or time in the past, with a time zone for timestamps.")


def _observed_input(item):
    if not isinstance(item, dict):
        raise pr.ProjectError("Each capture must be a JSON object.")
    label = str(item.get("label", "")).strip().lower()
    source = str(item.get("source", "")).strip().lower()
    non_observed = {"synthetic", "predicted", "mock"}
    if (
        item.get("synthetic") not in (None, False) or item.get("is_google") is False or item.get("real") is False
        or label in non_observed or source in non_observed
    ):
        raise pr.ProjectError("Synthetic, predicted and non-Google data cannot be imported as observed Google results.")


def _entry(provider, context, organic, panels, captured_at, *, imported, time_basis):
    query = context.get("q") or context.get("keyword") or context.get("query")
    if not isinstance(query, str) or not query.strip():
        raise pr.ProjectError("Each capture needs the original search query.")
    if str(context.get("engine", context.get("se", "google"))).lower() != "google":
        raise pr.ProjectError("Only Google web search captures are supported.")
    surface_type = str(context.get("type", "search")).lower()
    search_type = str(context.get("se_type", "organic")).lower()
    if surface_type != "search" or search_type != "organic" or context.get("tbm"):
        raise pr.ProjectError("Use Google's web search surface for this organic board.")
    if organic is not None and not isinstance(organic, list):
        raise pr.ProjectError("The organic result section must be a list.")
    if organic is None and not panels:
        raise pr.ProjectError("No organic results or result panels were supplied.")
    organic = _clip_credentials(organic)
    # On a first-page organic list without a single position field, the ordered
    # rows themselves supply the relative positions. A partly labeled list can
    # contain gaps, so an unlabeled row in it keeps an unknown position.
    first_page = str(context.get("start", 0)) == "0" and str(context.get("page", 1)) == "1"
    ordered_only = bool(organic) and provider in {"serpapi", "serper"} and first_page and all(
        isinstance(row, dict) and row.get("position") is None for row in organic
    )
    results = []
    for index, raw in enumerate(organic or [], start=1):
        if not isinstance(raw, dict):
            raise pr.ProjectError("Each organic result must be an object.")
        position = raw.get("rank_group") if provider == "dataforseo" else raw.get("position")
        if ordered_only:
            position = index
        url = raw.get("link") or raw.get("url")
        if position is None or not url:
            continue  # keep the raw row in the surface; no rank or URL can be inferred
        if isinstance(position, str) and position.isascii() and position.isdecimal():
            position = int(position)
        if type(position) is not int or position < 1:
            if not imported:
                continue
            raise pr.ProjectError("A recorded organic position must be a positive integer.")
        try:
            normalize_url(url)
        except (AttributeError, TypeError, ValueError) as exc:
            if not imported:
                continue
            raise pr.ProjectError("An organic result has an invalid web URL.") from exc
        results.append(pr.SerpResult(position, url, domain_of(url), str(raw.get("title") or ""),
                                     str(raw.get("snippet") or raw.get("description") or "")))
    results.sort(key=lambda row: row.position)
    location = context.get("location") or context.get("location_name") or context.get("location_code") or context.get("gl")
    language = context.get("hl") or context.get("language_code") or context.get("language_name")
    source = f"{'Imported ' if imported else ''}{provider} Google search capture"
    if ordered_only:
        source += " (positions from first-page organic list order)"
    return pr.SearchResults(
        search=query.strip(), results=results, source=source,
        provider=provider, pulled_at=_timestamp(captured_at), location=str(location) if location is not None else None,
        language=language, surface={
            "context": context, "organic": organic, "panels": _clip_credentials(panels),
            "position_basis": "first_page_organic_order" if ordered_only else "reported_positions",
            "capture_time_basis": time_basis if captured_at else "unknown",
        },
    )


def _parse_response(provider, payload, request, captured_at, imported, *, time_basis=None):
    time_basis = time_basis or ("supplied" if imported else "live_request")
    _observed_input(payload)
    if payload.get("provider") not in (None, provider):
        raise pr.ProjectError("The response identifies a different provider.")
    if payload.get("error") or payload.get("errors") or (payload.get("statusCode") or 200) != 200:
        raise pr.ProjectError("The saved response records a provider error.")
    if provider == "dataforseo":
        if payload.get("status_code", 20000) != 20000 or not isinstance(payload.get("tasks"), list):
            raise pr.ProjectError("A successful DataForSEO SERP response is required.")
        entries = []
        for task in payload["tasks"]:
            if not isinstance(task, dict) or task.get("status_code", 20000) != 20000 or not isinstance(task.get("result"), list):
                raise pr.ProjectError("A DataForSEO task failed or has no result.")
            specs = _context(task.get("data", {}))
            path = task.get("path")
            if path is not None and (not isinstance(path, list) or path[1:4] != ["serp", "google", "organic"]):
                raise pr.ProjectError("The DataForSEO task is not a Google organic SERP.")
            for result in task["result"]:
                if not isinstance(result, dict) or not isinstance(result.get("items"), list):
                    raise pr.ProjectError("A DataForSEO SERP needs a captured items list.")
                context = {**_context(request), **specs, **_context(result)}
                organic, panels = [], {}
                for item in result["items"]:
                    if not isinstance(item, dict) or not isinstance(item.get("type"), str):
                        raise pr.ProjectError("A DataForSEO result has no component type.")
                    if item["type"] == "organic":
                        organic.append(item)
                    else:
                        panels.setdefault(item["type"], []).append(item)
                entries.append(_entry(provider, context, organic, panels, result.get("datetime") or captured_at,
                                      imported=imported, time_basis="provider" if result.get("datetime") else time_basis))
        return entries
    if provider == "serper":
        params_key, organic_key = "searchParameters", "organic"
    elif provider == "serpapi":
        params_key, organic_key = "search_parameters", "organic_results"
    else:
        raise pr.ProjectError("Unsupported search provider.")
    params = {**_context(request), **_context(payload.get(params_key, {}))}
    for info in ("search_information", "searchInformation"):
        if isinstance(payload.get(info), dict):
            params[info] = _clip_credentials(payload[info])
    panels = {k: v for k, v in payload.items() if k not in _METADATA and isinstance(v, (list, dict))}
    return [_entry(provider, params, payload.get(organic_key), panels, captured_at, imported=imported, time_basis=time_basis)]


def live_search_results(provider, payload, request, query, captured_at):
    entries = _parse_response(provider, payload, request, captured_at, imported=False)
    if len(entries) != 1 or pr._fold(entries[0].search) != pr._fold(query):
        raise pr.ProjectError("The provider returned a different query or multiple result pages.")
    entry = entries[0]
    entry.search = query
    entry.surface["request_context"] = _context(request)
    # Project pulls have always bounded their working candidate list by the request
    # depth and kept the first occurrence of each page. The surface keeps every row.
    depth = int(request.get("num") or request.get("depth") or len(entry.results))
    kept = []
    seen = set()
    for row in entry.results[:depth]:
        key = pr.loose_key(row.url)
        if key not in seen:
            kept.append(row)
            seen.add(key)
    entry.results = kept
    return entry


def _captured_entries(payload, captured_at):
    for block in payload if isinstance(payload, list) else [payload]:
        _observed_input(block)
        block_time = block.get("captured_at") or block.get("pulled_at") or captured_at
        if "items" in block and "searchParameters" not in block and "tasks" not in block:
            if not isinstance(block["items"], list):
                raise pr.ProjectError("The archived capture must contain a list of records.")
            for item in block["items"]:
                _observed_input(item)
                if item.get("status") != 200 or not isinstance(item.get("raw"), str):
                    raise pr.ProjectError("An archive record lacks a successful raw response.")
                try:
                    raw = json.loads(item["raw"])
                except ValueError as exc:
                    raise pr.ProjectError("An archive record contains invalid JSON.") from exc
                q = item.get("query") or item.get("q")
                if not isinstance(q, str) or not q.strip():
                    raise pr.ProjectError("An archive record lacks its query.")
                entry = _parse_response("serper", raw, {"q": q}, item.get("start") or block_time, imported=True,
                                        time_basis="archive_start" if item.get("start") else "supplied")[0]
                if pr._fold(entry.search) != pr._fold(q):
                    raise pr.ProjectError("The archive and provider disagree on the query.")
                entry.surface["archive"] = {
                    "source": block.get("source") if isinstance(block.get("source"), str) else None,
                    "sha256": hashlib.sha256(item["raw"].encode()).hexdigest(),
                }
                yield entry
        elif "tasks" in block:
            yield from _parse_response("dataforseo", block, {}, block_time, imported=True)
        elif "search_parameters" in block:
            meta = block.get("search_metadata") or {}
            if not isinstance(meta, dict):
                raise pr.ProjectError("Invalid SerpAPI search metadata.")
            yield from _parse_response("serpapi", block, {}, meta.get("created_at") or block_time, imported=True,
                                       time_basis="provider" if meta.get("created_at") else "supplied")
        elif "searchParameters" in block:
            yield from _parse_response("serper", block, {}, block_time, imported=True)
        else:
            raise pr.ProjectError("Supply a Serper, SerpAPI or DataForSEO Google web search response.")


def _require_private_project(project):
    meta = ws.load_meta(project)
    public = os.getenv("RANKSIM_PUBLIC_DEMO", "").strip().lower() in {"1", "true", "yes"}
    if public or meta.dataset in {ws.DATASET_SYNTHETIC, ws.DATASET_HISTORICAL}:
        raise pr.ProjectError("Load captures into a private project for observed data.")


def import_serp_capture(project, payload, *, captured_at=None, add_searches=False) -> pr.ImportReport:
    """Write a private project snapshot from parsed provider JSON or archived Serper chunks."""
    _require_private_project(project)
    by_query = {}
    for entry in _captured_entries(payload, _timestamp(captured_at)):
        key = pr._fold(entry.search)
        if key in by_query:
            raise pr.ProjectError(f"Multiple captures for {entry.search}. Import one observation per query at a time.")
        by_query[key] = entry
    with _history_lock(project.dir / "capture"):
        return _save_capture(project, by_query, add_searches=add_searches)


def _save_capture(project, by_query, *, add_searches):
    from aeo.ranksim.groundtruth import write_label_set

    current = pr.load_project(project.slug, root=project.root)
    _require_private_project(current)
    spelling = {pr._fold(q): q for q in current.searches}
    extra = [e.search for key, e in by_query.items() if key not in spelling]
    added = extra if add_searches else []
    spelling.update({pr._fold(q): q for q in added})
    fresh = {}
    for key, entry in by_query.items():
        if key in spelling:
            entry.search = spelling[key]
            fresh[entry.search] = entry
    if not fresh:
        raise pr.ProjectError("The capture has no matching project searches. Add its queries to the project to import it.")

    previous = pr.latest_google(current)
    stored = previous.by_search() if previous else {}
    if added:
        pr.update_searches(current, add=added)
    project.searches, project.intents = current.searches, current.intents
    missing = [q for q in current.searches if q not in fresh]
    entries = [fresh.get(q) or stored[q] for q in current.searches if q in fresh or q in stored]
    written = pr.now_iso()
    source = ", ".join(sorted({e.source for e in fresh.values()}))
    pull_id = pr._new_pull_id(current, None)
    snapshot = pr.GoogleSnapshot(
        pull_id=pull_id, written_at=written, kind="import", searches=entries,
        note="Imported provider capture. Other searches retain their earlier source and time.",
    )
    report = pr.PullReport(
        project=current.slug, pull_id=pull_id, kind="import", started_at=written, finished_at=written,
        google_kind="import", google_note=snapshot.note, google_source=source,
        searches_total=len(current.searches), searches_with_results=sum(bool(e.results) for e in entries),
    )
    folder = current.dir / "pulls" / pull_id
    pr._write_json(folder / "pull.json", report.to_dict())
    label_source = "imported_serp"
    times = {e.pulled_at for e in entries if e.results}
    labels = [pr.SerpLabel(e.search, r.url, float(r.position), None, label_source) for e in entries for r in e.results]
    # Keep the existing label schema; publish the whole file atomically for concurrent readers.
    temporary_labels = folder / "labels.tmp"
    write_label_set(temporary_labels, label_source, next(iter(times)) if len(times) == 1 else None, labels)
    temporary_labels.replace(current.dir / "label.json")
    meta = ws.load_meta(current)
    if meta.dataset == ws.DATASET_NONE:
        meta.dataset = ws.DATASET_OBSERVED
        meta.dataset_label = "Imported Google search capture"
        ws.save_meta(current, meta)
    pr._write_json(folder / "google.json", snapshot.to_dict())
    return pr.ImportReport(
        project=current.slug, pull_id=pull_id, source=source, rows=sum(len(e.results) for e in fresh.values()),
        searches_imported=list(fresh), searches_missing=missing, searches_ignored=[] if add_searches else extra,
        searches_added=added,
    )
