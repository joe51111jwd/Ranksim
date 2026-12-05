"""Daily live-web sweep: fetch top-20 URLs, detect edits, backfill follow-up ranks, sync R2."""

from __future__ import annotations

import inspect
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from typing import Any

import httpx

from aeo.crawl.urls import assert_safe_url, domain_of
from aeo.errors import UnsafeURL
from aeo.ranksim.edit_features import compute_pct_text_changed, extract_edit_diff_features
from aeo.ranksim.forecast.asof import as_date
from aeo.ranksim.hygiene import (
    CleanHtmlResult,
    canonicalize_url,
    clean_and_classify_html,
    is_excluded_site,
)
from aeo.ranksim.r2_archive import R2Archive
from aeo.ranksim.web_store import WebStore

DEFAULT_USER_AGENT = "RanksimResearchBot/1.0 (+https://github.com/joe51111jwd/Ranksim)"
LIVE_EDIT_PCT_THRESHOLD = 0.03
FOLLOWUP_14D_MIN_DAYS = 10
FOLLOWUP_14D_MAX_DAYS = 21
FOLLOWUP_28D_MIN_DAYS = 24
FOLLOWUP_28D_MAX_DAYS = 42


def _safe_canonical(url: str) -> str:
    try:
        return canonicalize_url(url)
    except ValueError:
        return str(url or "").strip()


def _header_get(headers: Mapping[str, Any], name: str) -> str | None:
    target = name.lower()
    for k, v in headers.items():
        if str(k).lower() == target and v is not None:
            text = str(v).strip()
            return text or None
    return None


def _invoke_fetcher(
    fetcher: Callable[..., Any] | None,
    url: str,
    req_headers: dict[str, str],
    http_client: httpx.Client | None,
) -> tuple[int, str, dict[str, str]]:
    if fetcher is None:
        assert http_client is not None
        safe_url = assert_safe_url(url, resolve=True, keep_trailing_slash=True)
        resp = http_client.get(safe_url, headers=req_headers)
        resp_headers = {str(k): str(v) for k, v in resp.headers.items()}
        body = "" if resp.status_code == 304 else resp.text
        return int(resp.status_code), body, resp_headers

    sig = inspect.signature(fetcher)
    params = sig.parameters
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    if "headers" in params or has_var_kw:
        raw = fetcher(url, headers=req_headers)
    elif len([p for p in params.values() if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)]) >= 2:
        raw = fetcher(url, req_headers)
    else:
        raw = fetcher(url)

    if raw is None:
        return 500, "", {}
    if isinstance(raw, str):
        return 200, raw, {}
    if isinstance(raw, tuple):
        if len(raw) == 2:
            status, html = raw
            return int(status), str(html or ""), {}
        if len(raw) >= 3:
            status, html, hdrs = raw[0], raw[1], raw[2]
            return int(status), str(html or ""), dict(hdrs or {})
    if isinstance(raw, Mapping):
        hdrs = dict(raw.get("headers") or {})
        if raw.get("etag") and not _header_get(hdrs, "etag"):
            hdrs["ETag"] = str(raw["etag"])
        if raw.get("last_modified") and not _header_get(hdrs, "last-modified"):
            hdrs["Last-Modified"] = str(raw["last_modified"])
        status = int(raw.get("status_code") if raw.get("status_code") is not None else raw.get("status", 200))
        html = str(raw.get("html") if raw.get("html") is not None else raw.get("text", "") or "")
        return status, html, hdrs
    status = int(getattr(raw, "status_code", 200))
    hdrs = dict(getattr(raw, "headers", {}) or {})
    html = "" if status == 304 else str(getattr(raw, "text", "") or "")
    return status, html, hdrs


def _clean_result_from_version(row: Mapping[str, Any]) -> CleanHtmlResult:
    return CleanHtmlResult(
        url=str(row.get("url") or ""),
        canonical_url=str(row.get("canonical_url") or row.get("url") or ""),
        domain=str(row.get("domain") or ""),
        http_status=int(row.get("http_status") or 200),
        quarantine_status=str(row.get("quarantine_status") or "clean"),
        quarantine_reason=str(row.get("quarantine_reason") or ""),
        title=str(row.get("title") or ""),
        h1=str(row.get("h1") or ""),
        headings_text=str(row.get("headings_text") or ""),
        main_text=str(row.get("main_text") or ""),
        word_count=int(row.get("word_count") or 0),
        table_count=int(row.get("table_count") or 0),
        has_faq=bool(row.get("has_faq")),
        schema_types=list(row.get("schema_types") or []),
        updated_date=row.get("updated_date"),
        raw_html_sha256=str(row.get("raw_html_sha256") or ""),
        main_text_sha256=str(row.get("main_text_sha256") or ""),
        simhash64=str(row.get("simhash64") or ""),
        links=[],
        internal_link_count=int(row.get("internal_link_count") or 0),
        external_link_count=int(row.get("external_link_count") or 0),
    )


def sync_live_sweep(
    date_str: str,
    *,
    store: WebStore,
    readings: Sequence[dict[str, Any]],
    fetcher: Callable[..., Any] | None = None,
    r2: R2Archive | None = None,
    dry_run_r2: bool = False,
) -> dict[str, Any]:
    """Run one daily live-web sweep on clean readings:

    1. Hard-filter ``EXCLUDED_SITES``.
    2. Fetch unique top-20 URLs with conditional GET (``If-None-Match`` / ``If-Modified-Since``),
       run ``clean_and_classify_html``, and insert into ``WebStore`` with ``html_age_days=0.0``.
    3. Compare ``main_text_sha256`` against the previous clean version; if ``pct_text_changed >= 0.03``,
       insert an ``edit_events`` row (``source="live_sweep"``, ``edit_detected_date=date_str``).
    4. Scan existing live ``edit_events`` lacking ``rank_after`` (10-21 days old) or
       ``rank_after_28d`` (24-42 days old) and backfill from today's clean reading.
    5. Optionally sync new HTML versions to R2 via ``r2.sync_store_versions_to_r2``.
    """
    sweep_date: date = as_date(date_str)
    sweep_date_iso = sweep_date.isoformat()
    snapshot_id = f"live_sweep:{sweep_date_iso}"

    excluded_dropped = 0
    readings_clean = 0
    today_rank_map: dict[tuple[str, str], float] = {}
    prior_rank_by_date: dict[tuple[str, str], tuple[str, float]] = {}
    top20_by_url: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen_niches: set[str] = set()

    for raw in readings:
        if not isinstance(raw, Mapping):
            continue
        raw_url = str(raw.get("url") or "").strip()
        raw_domain = str(raw.get("domain") or "").strip()
        if not raw_url or is_excluded_site(raw_domain) or is_excluded_site(raw_url):
            if is_excluded_site(raw_domain) or is_excluded_site(raw_url):
                excluded_dropped += 1
            continue
        search = str(raw.get("search") or raw.get("keyword") or "").strip()
        if not search:
            continue
        obs_raw = raw.get("observed_date")
        obs_iso = as_date(obs_raw).isoformat() if obs_raw else sweep_date_iso
        pos_raw = raw.get("position")
        if pos_raw is None:
            continue
        try:
            pos = float(pos_raw)
        except (TypeError, ValueError):
            continue
        if pos < 1:
            continue

        canon_url = _safe_canonical(raw_url)
        domain = raw_domain.lower().removeprefix("www.") or domain_of(canon_url)
        if is_excluded_site(domain):
            excluded_dropped += 1
            continue

        niche = str(raw.get("niche") or "").strip() or "default"
        readings_clean += 1

        if obs_iso < sweep_date_iso:
            prev = prior_rank_by_date.get((search, canon_url))
            if prev is None or obs_iso > prev[0] or (obs_iso == prev[0] and pos < prev[1]):
                prior_rank_by_date[(search, canon_url)] = (obs_iso, pos)
            continue

        if obs_iso != sweep_date_iso:
            continue

        seen_niches.add(niche)
        cur_best = today_rank_map.get((search, canon_url))
        if cur_best is None or pos < cur_best:
            today_rank_map[(search, canon_url)] = pos

        if pos <= 20.0:
            top20_by_url[canon_url].append(
                {
                    "search": search,
                    "niche": niche,
                    "position": pos,
                    "raw_url": raw_url,
                    "domain": domain,
                    "prev_rank": raw.get("prev_rank") if raw.get("prev_rank") is not None else raw.get("rank_before"),
                }
            )

    existing_events = store.list_edit_events(clean_only=False)
    existing_today_keys = {
        (
            str(ev.get("search") or "").strip(),
            _safe_canonical(str(ev.get("url") or "")),
            str(ev.get("edit_detected_date") or ""),
        )
        for ev in existing_events
    }

    fetched_count = 0
    not_modified_count = 0
    clean_versions_inserted = 0
    quarantined_count = 0
    fetch_errors = 0
    edits_detected = 0

    own_http: httpx.Client | None = None
    if fetcher is None:
        own_http = httpx.Client(
            timeout=httpx.Timeout(20.0),
            follow_redirects=True,
            headers={"User-Agent": DEFAULT_USER_AGENT},
        )

    try:
        for canon_url, url_readings in sorted(top20_by_url.items()):
            primary = url_readings[0]
            raw_url = str(primary["raw_url"])
            primary_niche = str(primary["niche"] or "default")

            prev_clean = store.latest_version(canon_url, clean_only=True)
            req_headers: dict[str, str] = {"User-Agent": DEFAULT_USER_AGENT}
            if prev_clean is not None:
                if prev_clean.get("etag"):
                    req_headers["If-None-Match"] = str(prev_clean["etag"])
                if prev_clean.get("last_modified"):
                    req_headers["If-Modified-Since"] = str(prev_clean["last_modified"])

            try:
                status_code, html, resp_headers = _invoke_fetcher(fetcher, raw_url, req_headers, own_http)
            except (httpx.HTTPError, UnsafeURL, OSError, ValueError):
                fetch_errors += 1
                continue

            fetched_count += 1
            if status_code == 304:
                not_modified_count += 1
                continue

            resp_etag = _header_get(resp_headers, "etag")
            resp_last_modified = _header_get(resp_headers, "last-modified")

            clean = clean_and_classify_html(raw_url, html, http_status=status_code)
            version_id = store.insert_page_version(
                clean,
                niche=primary_niche,
                snapshot_id=snapshot_id,
                captured_at=sweep_date_iso,
                html_source="live_sweep",
                html_age_days=0.0,
                raw_html=html,
                etag=resp_etag,
                last_modified=resp_last_modified,
            )

            if not clean.is_clean:
                quarantined_count += 1
                continue

            clean_versions_inserted += 1
            if clean.links and hasattr(store, "replace_edges_for_source"):
                store.replace_edges_for_source(snapshot_id, primary_niche, canon_url, clean.links)

            prev_version = store.previous_clean_version(canon_url, version_id)
            if prev_version is None:
                continue

            prev_sha = str(prev_version.get("main_text_sha256") or "")
            if prev_sha == clean.main_text_sha256:
                continue

            pct = compute_pct_text_changed(str(prev_version.get("main_text") or ""), clean.main_text or "")
            if pct < LIVE_EDIT_PCT_THRESHOLD:
                continue

            prev_clean_obj = _clean_result_from_version(prev_version)
            t1_date = str(prev_version.get("captured_at") or sweep_date_iso)[:10]

            # Deduplicate per (search, canon_url) on today's sweep
            seen_searches: set[str] = set()
            for r_item in url_readings:
                search = str(r_item["search"])
                if search in seen_searches:
                    continue
                seen_searches.add(search)
                dedup_key = (search, canon_url, sweep_date_iso)
                if dedup_key in existing_today_keys:
                    continue

                explicit_prev = r_item.get("prev_rank")
                if explicit_prev is not None:
                    rank_before = float(explicit_prev)
                elif (search, canon_url) in prior_rank_by_date:
                    rank_before = float(prior_rank_by_date[(search, canon_url)][1])
                else:
                    rank_before = float(r_item["position"])

                diff_features = extract_edit_diff_features(prev_clean_obj, clean, search)
                event_niche = str(r_item.get("niche") or primary_niche)
                event = {
                    "url": canon_url,
                    "domain": clean.domain or str(r_item["domain"]),
                    "search": search,
                    "niche": event_niche,
                    "source": "live_sweep",
                    "before_version_id": int(prev_version["id"]),
                    "after_version_id": int(version_id),
                    "t1_date": t1_date,
                    "edit_detected_date": sweep_date_iso,
                    "t2_date": sweep_date_iso,
                    "rank_before": rank_before,
                    "rank_after": None,
                    "rank_after_28d": None,
                    "rank_delta": None,
                    "domain_median_delta": 0.0,
                    "in_core_update_window": False,
                    "is_control": False,
                    "diff_features": diff_features,
                }
                store.insert_edit_event(event)
                existing_today_keys.add(dedup_key)
                edits_detected += 1
    finally:
        if own_http is not None:
            own_http.close()

    # Backfill T+14d (10-21 days) and T+28d (24-42 days) observed ranks for prior live edit events
    followups_14d_updated = 0
    followups_28d_updated = 0
    for ev in store.list_edit_events(clean_only=False):
        source = ev.get("source")
        if source not in ("live_sweep", None, ""):
            continue
        detected_raw = ev.get("edit_detected_date")
        if not detected_raw:
            continue
        try:
            age_days = (sweep_date - as_date(str(detected_raw))).days
        except ValueError:
            continue

        need_14d = (
            FOLLOWUP_14D_MIN_DAYS <= age_days <= FOLLOWUP_14D_MAX_DAYS
            and ev.get("rank_after") is None
        )
        need_28d = (
            FOLLOWUP_28D_MIN_DAYS <= age_days <= FOLLOWUP_28D_MAX_DAYS
            and ev.get("rank_after_28d") is None
        )
        if not need_14d and not need_28d:
            continue

        ev_search = str(ev.get("search") or "").strip()
        ev_url = _safe_canonical(str(ev.get("url") or ""))
        if not ev_search or not ev_url:
            continue
        obs_rank = today_rank_map.get((ev_search, ev_url))
        if obs_rank is None:
            continue

        store.update_edit_event_followup(
            int(ev["id"]),
            rank_after=obs_rank if need_14d else None,
            rank_after_28d=obs_rank if need_28d else None,
            t3_28d_date=sweep_date_iso if need_28d else None,
        )
        if need_14d:
            followups_14d_updated += 1
        if need_28d:
            followups_28d_updated += 1

    r2_sync_report: dict[str, Any] | None = None
    if r2 is not None:
        niche_arg = next(iter(seen_niches)) if len(seen_niches) == 1 else None
        r2_sync_report = r2.sync_store_versions_to_r2(
            store,
            niche=niche_arg,
            dry_run=dry_run_r2,
        )

    return {
        "date": sweep_date_iso,
        "readings_total": len(readings),
        "readings_clean": readings_clean,
        "excluded_dropped": excluded_dropped,
        "unique_top20_urls": len(top20_by_url),
        "fetched": fetched_count,
        "not_modified": not_modified_count,
        "clean_versions_inserted": clean_versions_inserted,
        "quarantined": quarantined_count,
        "fetch_errors": fetch_errors,
        "edits_detected": edits_detected,
        "followups_14d_updated": followups_14d_updated,
        "followups_28d_updated": followups_28d_updated,
        "r2_sync": r2_sync_report,
    }
