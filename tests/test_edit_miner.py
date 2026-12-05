"""Comprehensive offline test suite for edit_miner, archive_diff, edit_features, and live_web_sweep."""

from __future__ import annotations

import gzip
import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from aeo.ranksim.archive_diff import (
    WAYBACK_USER_AGENT,
    ArchiveCapture,
    CommonCrawlClient,
    WaybackClient,
    extract_html_from_warc_record,
    fetch_archive_pair,
    fetch_archive_pairs_batch,
    select_causal_pair,
    wayback_raw_url,
)
from aeo.ranksim.edit_features import (
    classify_edit_with_llm,
    extract_edit_diff_features,
)
from aeo.ranksim.edit_miner import (
    detect_movers_and_controls,
    load_serp_history_from_panel,
)
from aeo.ranksim.hygiene import CleanHtmlResult, clean_and_classify_html
from aeo.ranksim.live_web_sweep import sync_live_sweep
from aeo.ranksim.llm import LlmReply
from aeo.ranksim.r2_archive import R2Archive, R2Config
from aeo.ranksim.web_store import WebStore


def _make_clean_html(
    *,
    title: str = "Heavy Civil Estimating Software Guide",
    h1: str = "Heavy Civil Estimating Software",
    headings: list[str] | None = None,
    paragraphs: list[str] | None = None,
    tables: int = 0,
    faq_schema: bool = False,
    updated_meta: str | None = None,
    internal_links: list[str] | None = None,
    external_links: list[str] | None = None,
) -> str:
    extra_heads = "".join(f"<h2>{h}</h2>" for h in (headings or ["Overview", "Cost Breakdown"]))
    body_paras = paragraphs or [
        "Contractors managing earthmoving projects rely on accurate takeoff calculations and crew scheduling workflows.",
        "Field supervisors compare planned excavation volumes against daily production reports to prevent budget overruns.",
        "Modern estimating tools unify equipment utilization, material haul rates, and subcontractor bid comparisons in one place.",
        "Project managers track change orders, weather delays, and progress billing milestones across multiple active job sites.",
    ]
    paras_html = "".join(f"<p>{p}</p>" for p in body_paras)
    tables_html = "".join(
        "<table><tr><th>Feature</th><th>Estimate</th></tr><tr><td>Grading</td><td>120 hrs</td></tr></table>"
        for _ in range(tables)
    )
    links_html = "".join(
        f'<p><a href="{href}">Internal link</a></p>' for href in (internal_links or [])
    ) + "".join(
        f'<p><a href="{href}">External reference</a></p>' for href in (external_links or [])
    )
    meta_html = (
        f'<meta property="article:modified_time" content="{updated_meta}">'
        if updated_meta
        else ""
    )
    schema_html = (
        '<script type="application/ld+json">'
        '{"@context":"https://schema.org","@type":"FAQPage","mainEntity":[{"@type":"Question","name":"What is civil takeoff?"}]}'
        "</script>"
        if faq_schema
        else '<script type="application/ld+json">{"@context":"https://schema.org","@type":"Article"}</script>'
    )
    return (
        "<!doctype html><html><head>"
        f"<title>{title}</title>{meta_html}{schema_html}"
        "</head><body><main>"
        f"<h1>{h1}</h1>{extra_heads}{paras_html}{tables_html}{links_html}"
        "</main></body></html>"
    )


def _gzip_warc(http_status_line: str, headers: dict[str, str], html_body: str) -> bytes:
    http_headers = "".join(f"{k}: {v}\r\n" for k, v in headers.items())
    http_block = f"{http_status_line}\r\n{http_headers}\r\n{html_body}".encode("utf-8")
    warc_block = (
        f"WARC/1.0\r\n"
        f"WARC-Type: response\r\n"
        f"WARC-Record-ID: <urn:uuid:12345678-1234-1234-1234-1234567890ab>\r\n"
        f"Content-Type: application/http; msgtype=response\r\n"
        f"Content-Length: {len(http_block)}\r\n"
        f"\r\n"
    ).encode("utf-8") + http_block + b"\r\n\r\n"
    return gzip.compress(warc_block)


# ---------------------------------------------------------------------------
# 1. edit_miner tests
# ---------------------------------------------------------------------------


def test_detect_movers_and_1to1_controls_deterministic():
    rows = [
        # M = 2026-04-10, M+1 = 2026-05-10 (30 days, outside core update windows)
        # Movers:
        # - climber: 12 -> 4 (delta +8)
        # - dropper: 3 -> 11 (delta -8)
        # - top-10 exit: 10 -> 11 (delta -1, still mover via top-10 exit!)
        # - top-10 entry from absent: absent(21) -> 8 (delta +13)
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-04-10", "position": 12, "url": "https://alpha.com/climb", "domain": "alpha.com"},
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-05-10", "position": 4, "url": "https://alpha.com/climb", "domain": "alpha.com"},
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-04-10", "position": 3, "url": "https://beta.com/drop", "domain": "beta.com"},
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-05-10", "position": 11, "url": "https://beta.com/drop", "domain": "beta.com"},
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-04-10", "position": 10, "url": "https://gamma.com/edge", "domain": "gamma.com"},
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-05-10", "position": 11, "url": "https://gamma.com/edge", "domain": "gamma.com"},
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-05-10", "position": 8, "url": "https://delta.com/new", "domain": "delta.com"},
        # Flat controls (|delta| <= 1.0, not top-10 entry/exit): 5 eligible for 4 movers
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-04-10", "position": 1, "url": "https://c1.com/p", "domain": "c1.com"},
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-05-10", "position": 1, "url": "https://c1.com/p", "domain": "c1.com"},
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-04-10", "position": 2, "url": "https://c2.com/p", "domain": "c2.com"},
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-05-10", "position": 2, "url": "https://c2.com/p", "domain": "c2.com"},
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-04-10", "position": 5, "url": "https://c3.com/p", "domain": "c3.com"},
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-05-10", "position": 6, "url": "https://c3.com/p", "domain": "c3.com"},
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-04-10", "position": 7, "url": "https://c4.com/p", "domain": "c4.com"},
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-05-10", "position": 7, "url": "https://c4.com/p", "domain": "c4.com"},
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-04-10", "position": 14, "url": "https://c5.com/p", "domain": "c5.com"},
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-05-10", "position": 15, "url": "https://c5.com/p", "domain": "c5.com"},
        # Too-wide gap (>65 days) must NOT be paired:
        {"search": "earthmoving software", "niche": "civil", "observed_date": "2026-08-01", "position": 19, "url": "https://alpha.com/climb", "domain": "alpha.com"},
    ]

    first = detect_movers_and_controls(rows, seed=42)
    second = detect_movers_and_controls(list(reversed(rows)), seed=42)
    assert first == second

    movers = [c for c in first if not c.is_control]
    controls = [c for c in first if c.is_control]
    assert len(movers) == 4
    assert len(controls) == 4  # 1:1 matched on exact (search, M -> M+1)
    assert all(abs(c.rank_delta) <= 1.0 for c in controls)

    by_url = {c.url: c for c in movers}
    assert by_url["https://alpha.com/climb"].rank_delta == 8.0
    assert by_url["https://beta.com/drop"].rank_delta == -8.0
    assert by_url["https://gamma.com/edge"].rank_delta == -1.0  # top-10 exit kept as mover
    assert by_url["https://delta.com/new"].rank_before == 21.0
    assert by_url["https://delta.com/new"].rank_delta == 13.0
    assert all(c.t2_date == "2026-05-10" for c in first)


def test_excludes_smartcrewhq_completely():
    rows = [
        {"search": "heavy civil software", "niche": "civil", "observed_date": "2026-04-10", "position": 1, "url": "https://www.smartcrewhq.com/features", "domain": "www.smartcrewhq.com"},
        {"search": "heavy civil software", "niche": "civil", "observed_date": "2026-05-10", "position": 10, "url": "https://www.smartcrewhq.com/features", "domain": "www.smartcrewhq.com"},
        {"search": "heavy civil software", "niche": "civil", "observed_date": "2026-04-10", "position": 15, "url": "https://blog.smartcrewhq.com/post", "domain": "blog.smartcrewhq.com"},
        {"search": "heavy civil software", "niche": "civil", "observed_date": "2026-05-10", "position": 2, "url": "https://blog.smartcrewhq.com/post", "domain": "blog.smartcrewhq.com"},
        {"search": "heavy civil software", "niche": "civil", "observed_date": "2026-04-10", "position": 12, "url": "https://rival.com/page", "domain": "rival.com"},
        {"search": "heavy civil software", "niche": "civil", "observed_date": "2026-05-10", "position": 3, "url": "https://rival.com/page", "domain": "rival.com"},
    ]
    cands = detect_movers_and_controls(rows)
    assert len(cands) == 1
    assert cands[0].domain == "rival.com"
    assert all("smartcrewhq" not in c.url and "smartcrewhq" not in c.domain for c in cands)


def test_filters_unrepaired_post_poison_cutoff_keeps_repaired():
    rows = [
        # Un-repaired post-2026-09-13 -> must be dropped
        {"search": "q1", "niche": "n", "observed_date": "2026-09-10", "position": 15, "url": "https://a.com/1", "domain": "a.com", "repaired": False},
        {"search": "q1", "niche": "n", "observed_date": "2026-10-10", "position": 2, "url": "https://a.com/1", "domain": "a.com", "repaired": False},
        # Repaired post-2026-09-13 -> must be kept
        {"search": "q2", "niche": "n", "observed_date": "2026-09-10", "position": 15, "url": "https://b.com/1", "domain": "b.com", "repaired": False},
        {"search": "q2", "niche": "n", "observed_date": "2026-10-10", "position": 2, "url": "https://b.com/1", "domain": "b.com", "repaired": True},
    ]
    cands = detect_movers_and_controls(rows)
    assert [(c.search, c.url, c.rank_delta) for c in cands] == [("q2", "https://b.com/1", 13.0)]


def test_domain_median_delta_core_update_window_and_priority_sorting():
    rows = [
        # 1) Non-core-update window (2026-04-10 -> 2026-05-10) site-wide mover:
        #    sitewide.com moves +6 on s1, +6 on s2, +4 on s3 -> domain_median_delta on s1 = median(6, 4) = 5.0
        #    |rank_delta - domain_median_delta| = |6 - 5| = 1.0 < 2.5 (NOT page-specific!)
        {"search": "s1", "niche": "n", "observed_date": "2026-04-10", "position": 12, "url": "https://sitewide.com/a", "domain": "sitewide.com"},
        {"search": "s1", "niche": "n", "observed_date": "2026-05-10", "position": 6, "url": "https://sitewide.com/a", "domain": "sitewide.com"},
        {"search": "s2", "niche": "n", "observed_date": "2026-04-10", "position": 12, "url": "https://sitewide.com/b", "domain": "sitewide.com"},
        {"search": "s2", "niche": "n", "observed_date": "2026-05-10", "position": 6, "url": "https://sitewide.com/b", "domain": "sitewide.com"},
        {"search": "s3", "niche": "n", "observed_date": "2026-04-10", "position": 10, "url": "https://sitewide.com/c", "domain": "sitewide.com"},
        {"search": "s3", "niche": "n", "observed_date": "2026-05-10", "position": 6, "url": "https://sitewide.com/c", "domain": "sitewide.com"},

        # 2) Non-core-update window page-specific mover (2026-04-10 -> 2026-05-10):
        #    focused.com jumps +7 on s1 while staying 0 on s2 and s3 -> domain_median_delta = 0.0, excess = 7.0 >= 2.5!
        {"search": "s1", "niche": "n", "observed_date": "2026-04-10", "position": 14, "url": "https://focused.com/a", "domain": "focused.com"},
        {"search": "s1", "niche": "n", "observed_date": "2026-05-10", "position": 7, "url": "https://focused.com/a", "domain": "focused.com"},
        {"search": "s2", "niche": "n", "observed_date": "2026-04-10", "position": 4, "url": "https://focused.com/b", "domain": "focused.com"},
        {"search": "s2", "niche": "n", "observed_date": "2026-05-10", "position": 4, "url": "https://focused.com/b", "domain": "focused.com"},
        {"search": "s3", "niche": "n", "observed_date": "2026-04-10", "position": 5, "url": "https://focused.com/c", "domain": "focused.com"},
        {"search": "s3", "niche": "n", "observed_date": "2026-05-10", "position": 5, "url": "https://focused.com/c", "domain": "focused.com"},

        # 3) Core update window (2026-05-15 -> 2026-06-15 overlaps May 2026 core update 2026-05-21..2026-06-02):
        {"search": "s4", "niche": "n", "observed_date": "2026-05-15", "position": 18, "url": "https://coremover.com/x", "domain": "coremover.com"},
        {"search": "s4", "niche": "n", "observed_date": "2026-06-15", "position": 2, "url": "https://coremover.com/x", "domain": "coremover.com"},

        # 4) Discover-only update window (2026-02-06 -> 2026-03-08) should NOT set in_core_update_window!
        {"search": "s5", "niche": "n", "observed_date": "2026-02-06", "position": 12, "url": "https://solo.com/d", "domain": "solo.com"},
        {"search": "s5", "niche": "n", "observed_date": "2026-03-08", "position": 5, "url": "https://solo.com/d", "domain": "solo.com"},
    ]

    cands = detect_movers_and_controls(rows)
    by_url = {c.url: c for c in cands}

    assert by_url["https://sitewide.com/a"].domain_median_delta == 5.0
    assert by_url["https://sitewide.com/a"].in_core_update_window is False
    assert by_url["https://focused.com/a"].domain_median_delta == 0.0
    assert by_url["https://focused.com/a"].in_core_update_window is False
    assert by_url["https://coremover.com/x"].in_core_update_window is True
    assert by_url["https://solo.com/d"].in_core_update_window is False
    assert by_url["https://solo.com/d"].domain_median_delta == 0.0

    # Non-core-update page-specific moves (focused.com/a and solo.com/d) sort strictly before
    # non-page-specific moves (sitewide.com/*) and core-update moves (coremover.com/x).
    urls_ordered = [c.url for c in cands]
    assert urls_ordered.index("https://focused.com/a") < urls_ordered.index("https://sitewide.com/a")
    assert urls_ordered.index("https://solo.com/d") < urls_ordered.index("https://coremover.com/x")
    assert urls_ordered.index("https://sitewide.com/a") < urls_ordered.index("https://coremover.com/x")


def test_load_serp_history_from_panel_parquet_and_jsonl(tmp_path: Path):
    panel_dir = tmp_path / "panel_labs" / "dataset=dfs_labs_historical" / "locale=US_en"
    panel_dir.mkdir(parents=True)
    table = pa.table(
        {
            "keyword": ["excavator software", "excavator software", "excavator software"],
            "locale": ["US_en", "US_en", "US_en"],
            "snapshot_date": [date(2026, 4, 1), date(2026, 10, 1), date(2026, 4, 1)],
            "rank": [3, 2, 1],
            "url": ["https://good.com/a", "https://good.com/a", "https://smartcrewhq.com/bad"],
            "site": ["good.com", "good.com", "smartcrewhq.com"],
            "poison_risk": [False, False, False],
        }
    )
    pq.write_table(table, panel_dir / "part-000.parquet")

    jsonl_path = tmp_path / "panel_labs" / "extra.jsonl"
    jsonl_path.write_text(
        json.dumps(
            {
                "search": "excavator software",
                "niche": "civil",
                "observed_date": "2026-05-02",
                "position": 9,
                "url": "https://other.com/b",
                "domain": "other.com",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    loaded = load_serp_history_from_panel(tmp_path / "panel_labs")
    assert len(loaded) == 3
    assert all("smartcrewhq" not in row["domain"] for row in loaded)
    post_cutoff = [r for r in loaded if r["observed_date"] == "2026-10-01"][0]
    assert post_cutoff["repaired"] is True


# ---------------------------------------------------------------------------
# 2. archive_diff tests
# ---------------------------------------------------------------------------


def test_select_causal_pair_strict_bracketing_rejects_lookahead():
    # t1 = 2026-04-01, t2 = 2026-05-01
    # Lookahead capture on 2026-05-02 MUST be rejected!
    only_lookahead = [
        ArchiveCapture("common_crawl", "20260320120000", "2026-03-20", "https://a.com/p", "D1"),
        ArchiveCapture("common_crawl", "20260502120000", "2026-05-02", "https://a.com/p", "D2"),
    ]
    assert select_causal_pair(only_lookahead, "2026-04-01", "2026-05-01") is None

    # Before capture older than 90d lookback must be rejected:
    too_old = [
        ArchiveCapture("wayback_id", "20251201120000", "2025-12-01", "https://a.com/p", "D0"),
        ArchiveCapture("wayback_id", "20260420120000", "2026-04-20", "https://a.com/p", "D2"),
    ]
    assert select_causal_pair(too_old, "2026-04-01", "2026-05-01", max_before_lookback_days=90) is None

    # Valid captures including exact boundary t1 and t2, plus a lookahead capture that must be ignored:
    captures = [
        ArchiveCapture("wayback_id", "20260215120000", "2026-02-15", "https://a.com/p", "D0"),
        ArchiveCapture("common_crawl", "20260401090000", "2026-04-01", "https://a.com/p", "D1"),
        ArchiveCapture("common_crawl", "20260415120000", "2026-04-15", "https://a.com/p", "D1"),
        ArchiveCapture("wayback_id", "20260501180000", "2026-05-01", "https://a.com/p", "D2"),
        ArchiveCapture("wayback_id", "20260510180000", "2026-05-10", "https://a.com/p", "D3"),
    ]
    picked = select_causal_pair(captures, "2026-04-01", "2026-05-01")
    assert picked is not None
    before, after, no_edit = picked
    assert before.captured_date == "2026-04-01"
    assert after.captured_date == "2026-05-01"  # never 2026-05-10!
    assert no_edit is False

    # Same digest => no_edit = True (for matched controls)
    same_digest = [
        ArchiveCapture("common_crawl", "20260328120000", "2026-03-28", "https://ctrl.com/p", "SAMEHASH"),
        ArchiveCapture("common_crawl", "20260420120000", "2026-04-20", "https://ctrl.com/p", "SAMEHASH"),
    ]
    picked_ctrl = select_causal_pair(same_digest, "2026-04-01", "2026-05-01")
    assert picked_ctrl is not None and picked_ctrl[2] is True


def test_wayback_client_enforces_id_url_rate_limit_and_user_agent():
    assert wayback_raw_url("20260415123000", "https://example.com/a") == (
        "https://web.archive.org/web/20260415123000id_/https://example.com/a"
    )
    with pytest.raises(ValueError):
        wayback_raw_url("badts", "https://example.com/a")

    seen_requests: list[httpx.Request] = []
    html_body = _make_clean_html(title="Wayback Example")

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        if "cdx/search/cdx" in str(request.url):
            return httpx.Response(
                200,
                json=[
                    ["timestamp", "original", "statuscode", "mimetype", "digest", "length"],
                    ["20260415123000", "https://example.com/a", "200", "text/html", "DIG1", "1234"],
                ],
            )
        assert "/web/20260415123000id_/https://example.com/a" in str(request.url)
        return httpx.Response(200, text=html_body)

    sleeps: list[float] = []
    now = [100.0]

    def fake_clock() -> float:
        return now[0]

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    http = httpx.Client(transport=httpx.MockTransport(handler))
    wb = WaybackClient(
        http=http,
        min_interval_seconds=3.0,
        clock=fake_clock,
        sleep=fake_sleep,
    )
    caps = wb.query_cdx("https://example.com/a", "2026-04-01", "2026-05-01")
    assert len(caps) == 1
    assert caps[0].source == "wayback_id"
    fetched = wb.fetch_html(caps[0])
    assert "Wayback Example" in fetched
    assert len(seen_requests) == 2
    assert all(req.headers.get("user-agent") == WAYBACK_USER_AGENT for req in seen_requests)
    assert sleeps == [3.0]


def test_common_crawl_warc_header_stripping_and_range_request():
    html_v1 = _make_clean_html(title="CC Extracted Page")
    warc_bytes = _gzip_warc(
        "HTTP/1.1 200 OK",
        {"Content-Type": "text/html; charset=utf-8", "Server": "nginx"},
        html_v1,
    )
    stripped = extract_html_from_warc_record(warc_bytes)
    assert stripped == html_v1
    assert "WARC/1.0" not in stripped
    assert "HTTP/1.1" not in stripped

    padding = b"X" * 100
    blob = padding + warc_bytes
    offset = len(padding)
    length = len(warc_bytes)
    seen_range: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "CC-MAIN-2026-18-index" in url:
            assert "filter=status%3A200" in url or "filter=status:200" in url
            assert "filter=mime%3Atext%2Fhtml" in url or "filter=mime:text/html" in url
            ndjson = json.dumps(
                {
                    "timestamp": "20260410100000",
                    "url": "https://example.com/cc",
                    "mime": "text/html",
                    "status": "200",
                    "digest": "CCDIGEST1",
                    "offset": str(offset),
                    "length": str(length),
                    "filename": "crawl-data/CC-MAIN-2026-18/segments/1/warc/test.warc.gz",
                }
            )
            return httpx.Response(200, text=ndjson + "\n")
        if "test.warc.gz" in url:
            rng = request.headers.get("range", "")
            seen_range.append(rng)
            assert rng == f"bytes={offset}-{offset + length - 1}"
            return httpx.Response(206, content=blob[offset : offset + length])
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    cc = CommonCrawlClient(http=http, crawl_ids=["CC-MAIN-2026-18"], max_workers=1)
    caps = cc.query_cdx("https://example.com/cc")
    assert len(caps) == 1
    html = cc.fetch_html(caps[0])
    assert html == html_v1
    assert seen_range == [f"bytes={offset}-{offset + length - 1}"]


def test_blitz_common_crawl_first_wayback_only_for_misses_and_hygiene_gate():
    html_before = _make_clean_html(title="Before Version", h1="Before Heading")
    html_after = _make_clean_html(
        title="After Version",
        h1="After Heading",
        paragraphs=[
            "Updated comprehensive earthmoving estimating breakdown with daily crew utilization metrics across active sites.",
            "Includes detailed excavator cycle time tables, fuel cost projections, and realistic haul route modeling.",
            "Project controllers compare baseline schedules with actual field production logs every single shift.",
            "Teams reduce rework and verify bid margins carefully before mobilizing heavy equipment to new sites.",
            "Superintendents coordinate trucking fleets, compaction testing, and material deliveries for highway grading.",
        ],
    )
    html_blocked = "<html><head><title>Just a moment...</title></head><body><div id='cf-browser-verification'>Verify you are human</div></body></html>"

    warc_b = _gzip_warc("HTTP/1.1 200 OK", {"Content-Type": "text/html"}, html_before)
    warc_a = _gzip_warc("HTTP/1.1 200 OK", {"Content-Type": "text/html"}, html_after)
    warc_blk = _gzip_warc("HTTP/1.1 200 OK", {"Content-Type": "text/html"}, html_blocked)

    wb_cdx_calls: list[str] = []

    def cc_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "CC-MAIN-2026-18-index" in u:
            target_url = request.url.params.get("url", "")
            if target_url == "https://cc-hit.com/p":
                lines = [
                    json.dumps({"timestamp": "20260328100000", "url": target_url, "digest": "B1", "offset": "0", "length": str(len(warc_b)), "filename": "f_b.warc.gz"}),
                    json.dumps({"timestamp": "20260420100000", "url": target_url, "digest": "A1", "offset": "0", "length": str(len(warc_a)), "filename": "f_a.warc.gz"}),
                ]
                return httpx.Response(200, text="\n".join(lines))
            if target_url == "https://quarantined.com/p":
                lines = [
                    json.dumps({"timestamp": "20260328100000", "url": target_url, "digest": "QB", "offset": "0", "length": str(len(warc_b)), "filename": "f_b.warc.gz"}),
                    json.dumps({"timestamp": "20260420100000", "url": target_url, "digest": "QA", "offset": "0", "length": str(len(warc_blk)), "filename": "f_blk.warc.gz"}),
                ]
                return httpx.Response(200, text="\n".join(lines))
            return httpx.Response(200, text="")
        if u.endswith("f_b.warc.gz"):
            return httpx.Response(206, content=warc_b)
        if u.endswith("f_a.warc.gz"):
            return httpx.Response(206, content=warc_a)
        if u.endswith("f_blk.warc.gz"):
            return httpx.Response(206, content=warc_blk)
        return httpx.Response(404)

    def wb_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "cdx/search/cdx" in u:
            target = request.url.params.get("url", "")
            wb_cdx_calls.append(target)
            if target == "https://wb-only.com/p":
                return httpx.Response(
                    200,
                    json=[
                        ["timestamp", "original", "statuscode", "mimetype", "digest", "length"],
                        ["20260325120000", target, "200", "text/html", "WB1", "100"],
                        ["20260422120000", target, "200", "text/html", "WB2", "200"],
                    ],
                )
            return httpx.Response(200, json=[])
        if "20260325120000id_" in u:
            return httpx.Response(200, text=html_before)
        if "20260422120000id_" in u:
            return httpx.Response(200, text=html_after)
        return httpx.Response(404)

    cc = CommonCrawlClient(
        http=httpx.Client(transport=httpx.MockTransport(cc_handler)),
        crawl_ids=["CC-MAIN-2026-18"],
        max_workers=2,
    )
    wb = WaybackClient(
        http=httpx.Client(transport=httpx.MockTransport(wb_handler)),
        min_interval_seconds=0.0,
    )

    batch = fetch_archive_pairs_batch(
        [
            ("https://cc-hit.com/p", "2026-04-01", "2026-05-01"),
            ("https://wb-only.com/p", "2026-04-01", "2026-05-01"),
            ("https://quarantined.com/p", "2026-04-01", "2026-05-01"),
        ],
        cc_client=cc,
        wayback_client=wb,
        max_workers=2,
    )

    # CC hit resolved cleanly without EVER touching Wayback CDX!
    assert "https://cc-hit.com/p" not in wb_cdx_calls
    assert batch[0] is not None
    assert batch[0].before.source == "common_crawl"
    assert batch[0].before_clean.is_clean and batch[0].after_clean.is_clean
    assert batch[0].no_edit is False

    # CC miss fell back to Wayback and succeeded cleanly
    assert "https://wb-only.com/p" in wb_cdx_calls
    assert batch[1] is not None
    assert batch[1].before.source == "wayback_id"

    # Quarantined after page was discarded
    assert batch[2] is None


# ---------------------------------------------------------------------------
# 3. edit_features tests
# ---------------------------------------------------------------------------


def test_extract_edit_diff_features_deterministic():
    before_html = _make_clean_html(
        title="Contractor Accounting Notes",
        h1="Accounting Basics",
        headings=["General Ledger", "Payroll"],
        paragraphs=[
            "Construction firms monitor accounts payable and vendor invoices across multiple field departments every month.",
            "Monthly reconciliations keep project budgets tightly aligned with general ledger cost codes and job records.",
            "Bookkeepers prepare weekly payroll reports and verify certified labor compliance files for public contracts.",
            "Auditors review quarterly balance sheets, equipment depreciation schedules, and retainage balances before closing periods.",
            "Regional controllers coordinate cash flow forecasts with bank credit lines and subcontractor payment approvals.",
        ],
        tables=0,
        faq_schema=False,
        updated_meta="2026-01-10",
        internal_links=["https://site.com/blog"],
        external_links=["https://irs.gov"],
    )
    after_html = _make_clean_html(
        title="Heavy Civil Estimating Software Guide",
        h1="Heavy Civil Estimating Software",
        headings=["General Ledger", "Payroll", "Dirt Work Estimating", "Bid Management"],
        paragraphs=[
            "Construction firms monitor accounts payable and heavy civil estimating software takeoff workflows closely.",
            "Heavy civil estimating software unifies dirt work bid calculation, equipment costing, and daily crew planning.",
            "Project teams compare cut and fill earthmoving quantities against historical production benchmarks and soil data.",
            "Civil contractors reduce bid errors and improve margin forecasting across highway and commercial sitework contracts.",
            "Additional section covering subcontractor quotes, material haul optimization, fuel escalation, and GPS grade control.",
        ],
        tables=1,
        faq_schema=True,
        updated_meta="2026-04-15",
        internal_links=["https://site.com/blog", "https://site.com/estimating", "https://site.com/pricing"],
        external_links=["https://irs.gov", "https://dot.gov"],
    )

    before_clean = clean_and_classify_html("https://site.com/guide", before_html)
    after_clean = clean_and_classify_html("https://site.com/guide", after_html)
    assert before_clean.is_clean and after_clean.is_clean

    feats = extract_edit_diff_features(
        before_clean,
        after_clean,
        "heavy civil estimating software",
        before_cat_pr=0.10,
        after_cat_pr=0.35,
    )

    assert 0.0 < feats["pct_text_changed"] <= 1.0
    assert feats["delta_word_count"] > 0
    assert feats["word_count_ratio"] > 1.0
    assert feats["title_changed"] is True
    assert feats["delta_bm25_title"] > 0.0
    assert feats["h1_changed"] is True
    assert feats["delta_bm25_h1"] > 0.0
    assert feats["delta_h2_count"] == 2
    assert feats["delta_bm25_headings"] > 0.0
    assert feats["delta_bm25_body"] > 0.0
    assert feats["delta_bm25f"] > 0.0
    assert feats["delta_table_count"] == 1
    assert feats["added_faq"] is True
    assert feats["added_schema_count"] == 2
    assert feats["added_schema_types"] == ["FAQPage", "Question"]
    assert feats["delta_internal_links"] == 2
    assert feats["delta_external_links"] == 1
    assert feats["updated_date_refreshed"] is True
    assert feats["delta_query_token_coverage"] > 0.0
    assert feats["delta_embedding_query_cosine"] > 0.0
    assert feats["delta_cat_internal_pagerank"] == pytest.approx(0.25)

    # Identical version produces zero change
    zero_feats = extract_edit_diff_features(before_clean, before_clean, "heavy civil estimating software")
    assert zero_feats["pct_text_changed"] == 0.0
    assert zero_feats["delta_word_count"] == 0
    assert zero_feats["updated_date_refreshed"] is False


def test_classify_edit_with_llm_cosmetic_skip_cache_budget_and_no_key(tmp_path: Path):
    base_html = _make_clean_html(title="Civil Takeoff Software")
    base_clean = clean_and_classify_html("https://site.com/p", base_html)

    # 1. Cosmetic < 2% text change skips LLM at $0
    minor_html = base_html.replace("budget overruns", "cost overruns")
    minor_clean = clean_and_classify_html("https://site.com/p", minor_html)

    class ExplodingLlm:
        available = True

        def complete(self, system: str, user: str) -> LlmReply:
            raise AssertionError("LLM must not be called for cosmetic_noise")

    cosmetic = classify_edit_with_llm(
        base_clean,
        minor_clean,
        "civil takeoff software",
        llm=ExplodingLlm(),
        cache_dir=tmp_path / "llm_cache",
    )
    assert cosmetic is not None
    assert cosmetic["edit_category"] == "cosmetic_noise"
    assert cosmetic["estimated_usd"] == 0.0

    # Major edit for remaining checks
    major_html = _make_clean_html(
        title="Civil Takeoff & Earthmoving Software Guide",
        h1="Complete Civil Takeoff Guide",
        paragraphs=[
            "Earthmoving contractors calculate cut and fill volumes directly from PDF contour plans and CAD surfaces.",
            "Automated trench takeoff tools compute pipe bedding, backfill tonnage, and topsoil stripping quantities fast.",
            "Estimating teams export phase-coded labor budgets straight into project cost tracking and billing systems.",
            "This major rewrite focuses specifically on highway grading, utility trenching, and commercial sitework bids.",
            "Field engineers compare surveyed terrain elevations against cross sections to verify earthwork quantities.",
        ],
    )
    major_clean = clean_and_classify_html("https://site.com/p", major_html)

    # 2. No API key configured -> returns None cleanly (never invents scores)
    assert (
        classify_edit_with_llm(
            base_clean,
            major_clean,
            "civil takeoff software",
            llm=None,
            cache_dir=tmp_path / "llm_cache",
        )
        is None
    )

    # 3. Stubbed/injected LLM returns strict parsed JSON and writes disk cache
    calls = {"n": 0}

    class FakeLlm:
        available = True

        def complete(self, system: str, user: str) -> LlmReply:
            calls["n"] += 1
            assert "Complete Civil Takeoff Guide" in user
            payload = {
                "edit_category": "topical_expansion",
                "intent_alignment_delta": 0.45,
                "specificity_depth_delta": 0.60,
                "before_relevance": 0.40,
                "after_relevance": 0.85,
                "summary": "Expanded page with concrete earthmoving takeoff workflows.",
            }
            return LlmReply(
                text=json.dumps(payload),
                provider="openrouter",
                stub=False,
                model="deepseek/deepseek-v4.1-flash-1017",
                input_tokens=400,
                output_tokens=80,
                estimated_usd=0.001,
            )

    cache_dir = tmp_path / "llm_cache"
    res1 = classify_edit_with_llm(
        base_clean,
        major_clean,
        "civil takeoff software",
        llm=FakeLlm(),
        cache_dir=cache_dir,
        max_usd=1.0,
    )
    assert res1 is not None
    assert res1["edit_category"] == "topical_expansion"
    assert res1["after_relevance"] == 0.85
    assert calls["n"] == 1

    # Expected cache key sha256(before_sha256 + after_sha256 + query)
    expected_key = hashlib.sha256(
        f"{base_clean.main_text_sha256}{major_clean.main_text_sha256}civil takeoff software".encode("utf-8")
    ).hexdigest()
    assert (cache_dir / f"{expected_key}.json").is_file()

    # Second call with exploding LLM hits disk cache at $0!
    res2 = classify_edit_with_llm(
        base_clean,
        major_clean,
        "civil takeoff software",
        llm=ExplodingLlm(),
        cache_dir=cache_dir,
    )
    assert res2 is not None
    assert res2["cache_hit"] is True
    assert res2["estimated_usd"] == 0.0
    assert res2["edit_category"] == "topical_expansion"

    # 4. Budget cap refuses calls when max_usd already spent
    res_over_cap = classify_edit_with_llm(
        base_clean,
        major_clean,
        "different query",
        llm=FakeLlm(),
        cache_dir=cache_dir,
        max_usd=0.0005,
    )
    assert res_over_cap is None
    assert calls["n"] == 1  # not called

    # 5. Invalid JSON from LLM returns None cleanly without caching
    class BrokenLlm:
        available = True

        def complete(self, system: str, user: str) -> LlmReply:
            return LlmReply(text="not-json", provider="openrouter", stub=False, model="m")

    assert (
        classify_edit_with_llm(
            base_clean,
            major_clean,
            "broken query",
            llm=BrokenLlm(),
            cache_dir=cache_dir,
            max_usd=25.0,
        )
        is None
    )


# ---------------------------------------------------------------------------
# 4. live_web_sweep tests
# ---------------------------------------------------------------------------


def test_live_sweep_conditional_get_edit_detection_and_followup_backfill(tmp_path: Path):
    db_path = tmp_path / "category_web.db"
    store = WebStore(db_path)
    r2 = R2Archive(
        R2Config(
            bucket="ranksim-test",
            local_mirror_dir=tmp_path / "r2_shards",
        )
    )

    html_v1 = _make_clean_html(
        title="Civil Fleet Software",
        h1="Civil Fleet Management",
        paragraphs=[
            "Equipment managers schedule preventive maintenance across dump trucks, graders, and heavy excavators.",
            "Telematics trackers log engine hours, idle fuel burn, and operator inspection checklists every day.",
            "Shop supervisors track spare parts inventory and work order turnaround across multiple regional yards.",
            "Dispatchers assign lowboy trailers and coordinate heavy equipment moves between active job sites.",
            "Fleet coordinators reconcile vendor repair invoices with monthly equipment rental budgets and job codes.",
        ],
    )
    html_v2 = _make_clean_html(
        title="Heavy Civil Equipment & Fleet Software",
        h1="Heavy Civil Fleet Software",
        headings=["Telematics", "Preventive Maintenance", "Cost Per Hour"],
        paragraphs=[
            "Heavy civil fleet software unifies equipment dispatching, GPS telematics, and preventive maintenance scheduling.",
            "Contractors track true cost per machine hour including fuel, tires, undercarriage wear, and operator wages.",
            "Automated fault alerts help field mechanics resolve hydraulic issues before costly project downtime occurs.",
            "Project estimators feed historical machine utilization directly into new heavy civil bid schedules accurately.",
            "Operations directors review utilization dashboards weekly to reallocate idle scrapers and dozers across divisions.",
        ],
        tables=1,
        faq_schema=True,
    )

    target_url = "https://fleetco.com/civil-fleet"
    deep_url = "https://deepco.com/rank25"

    # Day 0 (2026-10-01): initial clean capture + smartcrewhq excluded + rank-25 ignored for fetch + dedup same URL
    fetched_urls_d0: list[str] = []

    def fetcher_d0(url: str, headers: dict[str, str]):
        fetched_urls_d0.append(url)
        return (200, html_v1, {"ETag": '"v1-etag"', "Last-Modified": "Thu, 01 Oct 2026 00:00:00 GMT"})

    readings_d0 = [
        {"search": "heavy civil fleet software", "niche": "civil", "observed_date": "2026-10-01", "url": "https://smartcrewhq.com/fleet", "domain": "smartcrewhq.com", "position": 1},
        {"search": "heavy civil fleet software", "niche": "civil", "observed_date": "2026-10-01", "url": target_url, "domain": "fleetco.com", "position": 9},
        {"search": "civil equipment tracking", "niche": "civil", "observed_date": "2026-10-01", "url": target_url + "/", "domain": "fleetco.com", "position": 12},
        {"search": "heavy civil fleet software", "niche": "civil", "observed_date": "2026-10-01", "url": deep_url, "domain": "deepco.com", "position": 25},
    ]
    res_d0 = sync_live_sweep("2026-10-01", store=store, readings=readings_d0, fetcher=fetcher_d0, r2=r2, dry_run_r2=True)
    assert res_d0["excluded_dropped"] == 1
    assert res_d0["unique_top20_urls"] == 1
    assert fetched_urls_d0 == [target_url]
    assert res_d0["clean_versions_inserted"] == 1
    assert res_d0["edits_detected"] == 0
    assert res_d0["r2_sync"]["dry_run"] is True
    assert res_d0["r2_sync"]["pending_rows"] == 1

    latest_v1 = store.latest_version(target_url, clean_only=True)
    assert latest_v1 is not None
    assert latest_v1["html_age_days"] == 0.0
    assert latest_v1["etag"] == '"v1-etag"'

    # Day 1 (2026-10-02): conditional GET headers sent, 304 Not Modified handled cleanly
    seen_cond_headers: list[dict[str, str]] = []

    def fetcher_d1(url: str, headers: dict[str, str]):
        seen_cond_headers.append(headers)
        return (304, "", {})

    res_d1 = sync_live_sweep(
        "2026-10-02",
        store=store,
        readings=[
            {"search": "heavy civil fleet software", "niche": "civil", "observed_date": "2026-10-02", "url": target_url, "domain": "fleetco.com", "position": 9},
        ],
        fetcher=fetcher_d1,
    )
    assert seen_cond_headers[0]["If-None-Match"] == '"v1-etag"'
    assert seen_cond_headers[0]["If-Modified-Since"] == "Thu, 01 Oct 2026 00:00:00 GMT"
    assert res_d1["not_modified"] == 1
    assert res_d1["edits_detected"] == 0

    # Day 3 (2026-10-04): substantial edit (>=3% text changed) -> inserts live edit_events
    def fetcher_d3(url: str, headers: dict[str, str]):
        return (200, html_v2, {"ETag": '"v2-etag"'})

    res_d3 = sync_live_sweep(
        "2026-10-04",
        store=store,
        readings=[
            {"search": "heavy civil fleet software", "niche": "civil", "observed_date": "2026-10-04", "url": target_url, "domain": "fleetco.com", "position": 9},
        ],
        fetcher=fetcher_d3,
        r2=r2,
        dry_run_r2=False,
    )
    assert res_d3["edits_detected"] == 1
    assert res_d3["r2_sync"]["synced_rows"] >= 2
    events = store.list_edit_events(niche="civil", clean_only=True)
    assert len(events) == 1
    ev = events[0]
    assert ev["source"] == "live_sweep"
    assert ev["edit_detected_date"] == "2026-10-04"
    assert ev["rank_before"] == 9.0
    assert ev["rank_after"] is None
    assert ev["rank_after_28d"] is None
    assert ev["diff_features"]["pct_text_changed"] >= 0.03
    assert ev["diff_features"]["added_faq"] is True

    # Day 17 (2026-10-18, age=14d in 10..21d window): T+14d rank_after backfilled (even on 304!)
    res_d17 = sync_live_sweep(
        "2026-10-18",
        store=store,
        readings=[
            {"search": "heavy civil fleet software", "niche": "civil", "observed_date": "2026-10-18", "url": target_url, "domain": "fleetco.com", "position": 3},
        ],
        fetcher=lambda u, headers: (304, "", {}),
    )
    assert res_d17["followups_14d_updated"] == 1
    assert res_d17["followups_28d_updated"] == 0
    ev17 = store.list_edit_events(niche="civil")[0]
    assert ev17["rank_after"] == 3.0
    assert ev17["rank_after_28d"] is None

    # Day 31 (2026-11-01, age=28d in 24..42d window): T+28d rank_after_28d backfilled!
    res_d31 = sync_live_sweep(
        "2026-11-01",
        store=store,
        readings=[
            {"search": "heavy civil fleet software", "niche": "civil", "observed_date": "2026-11-01", "url": target_url, "domain": "fleetco.com", "position": 2},
        ],
        fetcher=lambda u, headers: (304, "", {}),
    )
    assert res_d31["followups_14d_updated"] == 0
    assert res_d31["followups_28d_updated"] == 1
    ev31 = store.list_edit_events(niche="civil")[0]
    assert ev31["rank_after"] == 3.0
    assert ev31["rank_after_28d"] == 2.0
    assert ev31["t3_28d_date"] == "2026-11-01"
    store.close()


def test_compact_diff_respects_6000_char_cap():
    from aeo.ranksim.edit_features import build_compact_diff

    long_lines_a = [f"Paragraph line alpha {i} covering earthmoving bid analytics and trenching." for i in range(150)]
    long_lines_b = [f"Paragraph line beta {i} covering heavy civil GPS grading and dispatch." for i in range(150)]
    before = CleanHtmlResult(
        url="https://a.com/long",
        canonical_url="https://a.com/long",
        domain="a.com",
        http_status=200,
        quarantine_status="clean",
        quarantine_reason="",
        title="Old Title",
        h1="Old H1",
        headings_text="H2 A\nH2 B",
        main_text="\n".join(long_lines_a),
        word_count=1500,
        table_count=0,
        has_faq=False,
        schema_types=[],
        updated_date=None,
        raw_html_sha256="a" * 64,
        main_text_sha256="b" * 64,
        simhash64="0" * 16,
    )
    after = CleanHtmlResult(
        url="https://a.com/long",
        canonical_url="https://a.com/long",
        domain="a.com",
        http_status=200,
        quarantine_status="clean",
        quarantine_reason="",
        title="New Title",
        h1="New H1",
        headings_text="H2 A\nH2 C",
        main_text="\n".join(long_lines_b),
        word_count=1500,
        table_count=0,
        has_faq=False,
        schema_types=[],
        updated_date=None,
        raw_html_sha256="c" * 64,
        main_text_sha256="d" * 64,
        simhash64="0" * 16,
    )
    diff = build_compact_diff(before, after, max_chars=6000)
    assert len(diff) <= 6000
    assert "Old Title" in diff and "New Title" in diff


def test_archive_diff_excludes_smartcrewhq_and_discovers_crawls():
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/collinfo.json"):
            return httpx.Response(
                200,
                json=[
                    {"id": "CC-MAIN-2026-18", "from": "2026-04-01T00:00:00Z", "to": "2026-04-20T00:00:00Z"},
                    {"id": "CC-MAIN-2024-10", "from": "2024-02-01T00:00:00Z", "to": "2024-02-15T00:00:00Z"},
                ],
            )
        raise AssertionError(f"Unexpected network call: {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    cc = CommonCrawlClient(http=http, crawl_ids=None)
    assert cc.discover_crawls("2026-04-01", "2026-05-01") == ["CC-MAIN-2026-18"]
    assert fetch_archive_pair("https://www.smartcrewhq.com/", "2026-04-01", "2026-05-01", cc_client=cc, wayback_client=None) is None


def test_live_sweep_quarantined_fetch_does_not_trigger_edit_event(tmp_path: Path):
    store = WebStore(tmp_path / "q.db")
    clean_html = _make_clean_html(title="Healthy Page")
    url = "https://healthy.com/guide"

    res1 = sync_live_sweep(
        "2026-10-01",
        store=store,
        readings=[{"search": "civil software", "niche": "civil", "observed_date": "2026-10-01", "url": url, "domain": "healthy.com", "position": 4}],
        fetcher=lambda u, headers: (200, clean_html, {}),
    )
    assert res1["clean_versions_inserted"] == 1

    # Next day returns 403 Cloudflare block -> quarantined, must NOT insert an edit_event!
    res2 = sync_live_sweep(
        "2026-10-02",
        store=store,
        readings=[{"search": "civil software", "niche": "civil", "observed_date": "2026-10-02", "url": url, "domain": "healthy.com", "position": 4}],
        fetcher=lambda u, headers: (403, "<html><title>Attention Required</title><body>Access denied</body></html>", {}),
    )
    assert res2["quarantined"] == 1
    assert res2["edits_detected"] == 0
    assert store.list_edit_events() == []
    store.close()

