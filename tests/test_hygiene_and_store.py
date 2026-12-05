"""Tests for HTML hygiene, quarantine classifier, WebStore, and R2 Parquet archive."""

from __future__ import annotations

import io
import os
import sqlite3
import threading
from pathlib import Path
from unittest.mock import MagicMock

import pyarrow.parquet as pq
import pytest

from aeo.ranksim import hygiene, r2_archive, web_store
from aeo.ranksim.hygiene import (
    CleanHtmlResult,
    ExtractedLink,
    canonicalize_url,
    clean_and_classify_html,
    content_sha256,
    hamming_distance,
    simhash64,
)
from aeo.ranksim.r2_archive import R2Archive, R2Config
from aeo.ranksim.web_store import WebStore, compress_html, decompress_html


def _clean_article_html(
    *,
    body_paragraphs: list[str] | None = None,
    nav_links: str = '<a href="/about">About</a><a href="https://blog.example.com/news">Blog</a>',
    body_links: str = '<a href="/features/takeoff">Earthwork Takeoff</a><a href="https://partner.org/guide">Partner Guide</a>',
    canonical_href: str | None = "https://example.com/guides/heavy-civil/?utm_source=google#top",
    extra_head: str = "",
    table_html: str = "",
) -> str:
    paragraphs = body_paragraphs or [
        (
            "Heavy civil construction contractors rely on accurate earthmoving takeoff and field tracking "
            "software to manage crew schedules, equipment utilization, daily production quantities, and "
            "job cost reporting across complex highway and utility infrastructure projects."
        ),
        (
            "Modern estimating workflows connect digital terrain models with unit-price bid sheets so "
            "project managers can compare planned cut and fill volumes against actual truck loads "
            "hauled every shift without manual spreadsheet reconciliation errors."
        ),
    ]
    body = "".join(f"<p>{p}</p>" for p in paragraphs)
    canon_tag = f'<link rel="canonical" href="{canonical_href}">' if canonical_href else ""
    return f"""<!doctype html>
<html>
<head>
  <title>Heavy Civil Estimating Guide | Example</title>
  {canon_tag}
  <meta property="article:modified_time" content="2026-11-12T10:30:00Z">
  <script type="application/ld+json">
  {{"@context": "https://schema.org", "@graph": [{{"@type": "Article", "dateModified": "2026-11-12"}}, {{"@type": "FAQPage"}}]}}
  </script>
  {extra_head}
</head>
<body>
  <header>
    <nav class="main-nav" role="navigation">{nav_links}</nav>
  </header>
  <aside>Promoted sidebar widget with cookie notice</aside>
  <main>
    <article>
      <h1>Heavy Civil Estimating Guide</h1>
      <h2>Frequently Asked Questions</h2>
      {body}
      <p>Read more in {body_links}.</p>
      {table_html}
    </article>
  </main>
  <footer>
    <a href="/privacy">Privacy Policy</a>
    <p>Copyright 2026 Example Corp Nav Boilerplate</p>
  </footer>
</body>
</html>"""


# ---------------------------------------------------------------------------
# Hygiene: URL canonicalization, hashes, SimHash64
# ---------------------------------------------------------------------------


def test_canonicalize_url_normalizes_scheme_host_slashes_and_tracking():
    raw = "HTTPS://Example.COM:443//blog//post///?utm_source=x&utm_medium=cpc&fbclid=123&gclid=456&ref=tw&mc_cid=9&msclkid=7&page=2#sec"
    assert canonicalize_url(raw) == "https://example.com/blog/post?page=2"
    assert canonicalize_url("http://EXAMPLE.com:80") == "http://example.com/"
    assert canonicalize_url("http://example.com:8080/a/") == "http://example.com:8080/a"
    with pytest.raises(ValueError):
        canonicalize_url("mailto:test@example.com")


def test_content_sha256_and_simhash64_near_duplicate_detection():
    t1 = "Heavy civil contractors track earthmoving quantities and daily crew production rates accurately."
    t2 = "  HEAVY   civil contractors track  earthmoving quantities\nand daily crew production rates accurately. "
    assert content_sha256(t1) == content_sha256(t2)

    base = (
        "Heavy civil construction contractors manage complex grading, excavation, underground utilities, "
        "stormwater drainage, and concrete paving schedules across multi-year infrastructure projects. "
        "Estimating teams build detailed quantity takeoffs from CAD surface models to forecast equipment "
        "hours, haul truck cycles, fuel consumption, aggregate tonnage, and daily crew labor costs. "
        "When field supervisors capture accurate production quantities each shift, project managers can "
        "spot budget variances early and protect contract margins before costly rework accumulates."
    )
    near_dup = base.replace("stormwater drainage", "culvert installation").replace("fuel consumption", "diesel burn")
    unrelated = (
        "Artisan sourdough bakers ferment natural levain cultures using stone-milled organic wheat flour, "
        "filtered spring water, and sea salt to develop open crumb structure and blistered golden crusts. "
        "Controlling dough hydration, bulk fermentation ambient temperatures, gentle coil folds, and high "
        "heat Dutch oven steam produces consistent bakery loaves with balanced lactic tang."
    )
    h_base = simhash64(base)
    h_near = simhash64(near_dup)
    h_other = simhash64(unrelated)

    assert len(h_base) == 16
    assert h_base == h_base.lower()
    assert h_base == simhash64(base)
    assert hamming_distance(h_base, h_base) == 0
    assert hamming_distance(h_base, h_near) <= 8
    assert hamming_distance(h_base, h_other) > hamming_distance(h_base, h_near)


# ---------------------------------------------------------------------------
# Hygiene: quarantine classification & extraction
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "html", "expected"),
    [
        (200, "", "error"),
        (200, "   \n  ", "error"),
        (500, "<html><body>Internal Server Error</body></html>", "error"),
        (404, "<html><body>Not Found</body></html>", "error"),
        (410, "<html><body>Gone</body></html>", "error"),
        (403, "<html><body>Forbidden</body></html>", "bot_block"),
        (429, "<html><body>Too Many Requests</body></html>", "bot_block"),
        (503, "<html><body>Service Unavailable</body></html>", "bot_block"),
        (200, "<html><head><title>Just a moment...</title></head><body>Checking browser</body></html>", "bot_block"),
        (200, "<html><body><div id='cf-browser-verification'>Verify you are human</div></body></html>", "bot_block"),
        (200, "<html><head><title>Attention Required!</title></head><body>DataDome / PerimeterX / Incapsula Access Denied</body></html>", "bot_block"),
        (200, "<html><head><title>404 - Page Not Found</title></head><body><h1>Nothing Found</h1><p>That page doesn't exist.</p></body></html>", "soft_404"),
        (200, "<html><body><div id='root'></div><noscript>Please enable JavaScript to continue.</noscript></body></html>", "js_shell"),
        (200, "<html><body><div id='__next'></div></body></html>", "js_shell"),
        (200, "<html><body><h1>Article Preview</h1><p>Please sign in to continue reading or create an account to view full text.</p></body></html>", "login_wall"),
        (401, "<html><body><p>Log in to view this resource.</p></body></html>", "login_wall"),
        (200, "<html><body><p>Just a tiny snippet with only eleven words on this page.</p></body></html>", "thin"),
    ],
)
def test_quarantine_statuses(status: int, html: str, expected: str):
    res = clean_and_classify_html("https://example.com/test", html, http_status=status)
    assert res.quarantine_status == expected
    assert res.is_clean is (expected == "clean")


def test_spam_doorway_detection_closes_b10():
    casino_html = (
        "<html><head><title>Slot Gacor Hari Ini</title></head><body><main>"
        "<p>Best online casino slots free spins no deposit bonus jackpot poker online sports betting.</p>"
        "</main></body></html>"
    )
    assert clean_and_classify_html("https://spam1.example/a", casino_html).quarantine_status == "spam_doorway"

    pharma_html = (
        "<html><body><main><p>Order buy viagra and cheap cialis from our online pharmacy with no prescription needed today.</p>"
        "</main></body></html>"
    )
    assert clean_and_classify_html("https://spam2.example/b", pharma_html).quarantine_status == "spam_doorway"

    crypto_html = (
        "<html><body><main><p>Claim free crypto in our airdrop claim presale token 100x gem connect wallet now!</p>"
        "</main></body></html>"
    )
    assert clean_and_classify_html("https://spam3.example/c", crypto_html).quarantine_status == "spam_doorway"

    gibberish_words = " ".join(["xqzp", "btrw", "klmn", "vqzr", "zxcv", "nmjk", "qwrt", "dfgh", "plkj", "mnbv"] * 3)
    gibberish_html = f"<html><body><main><p>{gibberish_words}</p></main></body></html>"
    assert clean_and_classify_html("https://spam4.example/d", gibberish_html).quarantine_status == "spam_doorway"

    ext_links = " ".join(f'<a href="https://ext{i}.example.net/offer">deal</a>' for i in range(18))
    link_farm_html = f"<html><body><main><p>Top deals: {ext_links}</p></main></body></html>"
    res_farm = clean_and_classify_html("https://spam5.example/e", link_farm_html)
    assert res_farm.external_link_count == 18
    assert res_farm.quarantine_status == "spam_doorway"


def test_clean_extraction_boilerplate_links_and_bs4_fallback(monkeypatch: pytest.MonkeyPatch):
    html = _clean_article_html(table_html="<table><tr><th>Col</th></tr><tr><td>Val</td></tr></table>")

    # Test with trafilatura (if installed) and also explicitly test BeautifulSoup/lxml fallback.
    for disable_traf in (False, True):
        if disable_traf:
            monkeypatch.setattr(hygiene, "trafilatura", None)
        res = clean_and_classify_html("https://www.example.com/guides/heavy-civil", html)
        assert res.is_clean
        assert res.quarantine_status == "clean"
        assert res.canonical_url == "https://example.com/guides/heavy-civil"
        assert res.domain == "example.com"
        assert res.title == "Heavy Civil Estimating Guide | Example"
        assert res.h1 == "Heavy Civil Estimating Guide"
        assert "Heavy Civil Estimating Guide" in res.headings_text
        assert "Frequently Asked Questions" in res.headings_text
        assert res.table_count == 1
        assert res.has_faq is True
        assert res.schema_types == ["Article", "FAQPage"]
        assert res.updated_date == "2026-11-12T10:30:00Z"
        assert res.word_count >= 60
        assert "Copyright 2026 Example Corp Nav Boilerplate" not in res.main_text
        assert "Promoted sidebar widget" not in res.main_text

        by_url = {(link.url, link.edge_type): link for link in res.links}
        assert ("https://www.example.com/about", "internal_nav") in by_url
        assert ("https://blog.example.com/news", "internal_nav") in by_url
        assert ("https://www.example.com/privacy", "internal_nav") in by_url
        assert ("https://www.example.com/features/takeoff", "internal_body") in by_url
        assert ("https://partner.org/guide", "cross_domain") in by_url
        assert res.internal_link_count == 4
        assert res.external_link_count == 1


def test_ssr_page_with_root_or_next_id_is_not_js_shell():
    inner = " ".join(["Heavy civil scheduling and cost tracking platform for earthwork crews."] * 15)
    html = f"<html><head><title>Features</title></head><body><div id='__next'><main><h1>Features</h1><p>{inner}</p></main></div></body></html>"
    res = clean_and_classify_html("https://example.com/features", html)
    assert res.quarantine_status == "clean"


def test_excluded_sites_enforcement_across_hygiene_store_and_r2(tmp_path: Path):
    html = _clean_article_html()
    for bad_url in (
        "https://smartcrewhq.com/pricing",
        "https://www.smartcrewhq.com/",
        "https://blog.smartcrewhq.com/dirtwork",
    ):
        with pytest.raises(ValueError, match="excluded client site"):
            clean_and_classify_html(bad_url, html)

    bad_canon_html = _clean_article_html(canonical_href="https://www.smartcrewhq.com/guides/heavy-civil")
    with pytest.raises(ValueError, match="excluded client site"):
        clean_and_classify_html("https://mirror.example.org/page", bad_canon_html)

    # Third-party page linking to smartcrewhq.com must not leak excluded links into ExtractedLink.
    html_linking_client = _clean_article_html(
        body_links='<a href="https://www.smartcrewhq.com/compare">SmartCrew</a><a href="https://other.org/x">Other</a>'
    )
    cleaned = clean_and_classify_html("https://directory.example.org/list", html_linking_client)
    assert all("smartcrewhq.com" not in link.url for link in cleaned.links)

    store = WebStore(tmp_path / "web.db")
    try:
        fake_res = CleanHtmlResult(
            url="https://sub.smartcrewhq.com/p",
            canonical_url="https://sub.smartcrewhq.com/p",
            domain="sub.smartcrewhq.com",
            http_status=200,
            quarantine_status="clean",
            quarantine_reason="",
            title="t",
            h1="h",
            headings_text="",
            main_text="word " * 70,
            word_count=70,
            table_count=0,
            has_faq=False,
            schema_types=[],
            updated_date=None,
            raw_html_sha256="a" * 64,
            main_text_sha256="b" * 64,
            simhash64="0" * 16,
        )
        with pytest.raises(ValueError, match="excluded client site"):
            store.insert_page_version(fake_res, niche="heavy_civil", snapshot_id="s1", captured_at="2026-11-10")
        with pytest.raises(ValueError, match="excluded client site"):
            store.upsert_domain("blog.smartcrewhq.com", niche="heavy_civil")
        with pytest.raises(ValueError, match="excluded client site"):
            store.insert_edges(
                "s1",
                "heavy_civil",
                [{"source_url": "https://other.com/a", "target_url": "https://www.smartcrewhq.com/"}],
            )
        with pytest.raises(ValueError, match="excluded client site"):
            store.replace_edges_for_source("s1", "heavy_civil", "https://smartcrewhq.com/a", [])
        with pytest.raises(ValueError, match="excluded client site"):
            store.insert_edit_event({"url": "https://www.smartcrewhq.com/a", "niche": "heavy_civil"})
    finally:
        store.close()

    archive = R2Archive(R2Config(bucket="b", endpoint="https://r2.invalid", access_key_id="k", secret_access_key="s", local_mirror_dir=tmp_path / "r2"))
    with pytest.raises(ValueError, match="excluded client site"):
        archive.write_shard(
            [{"url": "https://smartcrewhq.com/p", "raw_html": "<html></html>"}],
            niche="heavy_civil",
            snapshot_date="2026-11-10",
            dry_run=True,
        )


# ---------------------------------------------------------------------------
# WebStore: append-only versioning, edges, domains, edit events, compression
# ---------------------------------------------------------------------------


def test_web_store_versioning_edges_domains_and_edits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "category_web.db"
    store = WebStore(db_path)
    try:
        # Check WAL and foreign keys pragmas.
        mode = store._conn.execute("PRAGMA journal_mode").fetchone()[0]
        fk = store._conn.execute("PRAGMA foreign_keys").fetchone()[0]
        assert str(mode).lower() == "wal"
        assert int(fk) == 1

        html_v1 = _clean_article_html(canonical_href="https://rival.com/guide")
        html_v2 = _clean_article_html(
            canonical_href="https://rival.com/guide",
            body_paragraphs=[
                (
                    "Updated comprehensive heavy civil earthmoving guide with expanded pricing benchmarks, "
                    "excavator cycle time calculations, and fleet productivity metrics across regional road "
                    "construction projects, commercial site preparation, and utility trenching work."
                ),
                (
                    "Detailed job cost analysis helps estimators avoid material shortfalls, equipment idle time, "
                    "subcontractor billing discrepancies, and schedule delays across multi-phase highway contracts "
                    "while improving bid accuracy on public infrastructure tenders."
                ),
            ],
        )
        res_v1 = clean_and_classify_html("https://rival.com/guide/?utm_source=bing", html_v1)
        res_thin = clean_and_classify_html("https://rival.com/guide", "<html><body><p>Temporarily short</p></body></html>")
        res_v2 = clean_and_classify_html("https://rival.com/guide", html_v2)
        assert res_v1.is_clean and res_v2.is_clean and res_thin.quarantine_status == "thin"

        v1_id = store.insert_page_version(
            res_v1,
            niche="heavy_civil",
            snapshot_id="snap-01",
            captured_at="2026-11-01T12:00:00Z",
            raw_html=html_v1,
            etag='"v1"',
        )
        # Exercise zlib fallback path on second insert.
        monkeypatch.setattr(web_store, "zstd", None)
        thin_id = store.insert_page_version(
            res_thin,
            niche="heavy_civil",
            snapshot_id="snap-02",
            captured_at="2026-11-05T12:00:00Z",
            raw_html="<html><body><p>Temporarily short</p></body></html>",
        )
        v2_id = store.insert_page_version(
            res_v2,
            niche="heavy_civil",
            snapshot_id="snap-03",
            captured_at="2026-11-10T12:00:00Z",
            raw_html=html_v2,
        )
        assert v1_id < thin_id < v2_id

        latest_clean = store.latest_version("https://rival.com/guide/", clean_only=True)
        assert latest_clean is not None and latest_clean["id"] == v2_id
        assert decompress_html(latest_clean["raw_html_zstd"]) == html_v2

        prev_clean = store.previous_clean_version("https://rival.com/guide", before_id=v2_id)
        assert prev_clean is not None and prev_clean["id"] == v1_id
        # Decompress zstd payload even when web_store.zstd was patched out? Restore zstd first if needed.
        assert store.get_version(thin_id)["quarantine_status"] == "thin"

        # Insert a clean version on another URL and list latest clean versions.
        other_res = clean_and_classify_html("https://peer.org/post", _clean_article_html())
        other_id = store.insert_page_version(other_res, niche="heavy_civil", snapshot_id="snap-03", captured_at="2026-11-10T12:00:00Z")
        latest_all = store.list_latest_clean_versions(niche="heavy_civil")
        assert {row["id"] for row in latest_all} == {v2_id, other_id}

        # Edges: insert and replace_edges_for_source
        inserted = store.insert_edges(
            "snap-03",
            "heavy_civil",
            [
                {"source_url": "https://rival.com/guide", "target_url": "https://rival.com/about", "edge_type": "internal_nav", "anchor_text": "About"},
                {"source_url": "https://rival.com/guide", "target_url": "https://peer.org/post", "edge_type": "cross_domain", "anchor_text": "Peer"},
            ],
        )
        assert inserted == 2
        replaced = store.replace_edges_for_source(
            "snap-03",
            "heavy_civil",
            "https://rival.com/guide",
            [{"target_url": "https://rival.com/pricing", "edge_type": "internal_body", "anchor_text": "Pricing"}],
        )
        assert replaced == 1
        edges = store.list_edges(niche="heavy_civil", edge_types=["internal_body"])
        assert len(edges) == 1 and edges[0]["target_url"] == "https://rival.com/pricing"

        # Domains: partial upsert preserves prior fields
        store.upsert_domain("www.rival.com", niche="heavy_civil", tranco_rank=12500)
        store.upsert_domain("rival.com", cc_pagerank=0.0042)
        domains = store.list_domains(niche="heavy_civil")
        assert len(domains) == 1
        assert domains[0]["domain"] == "rival.com"
        assert domains[0]["tranco_rank"] == 12500
        assert domains[0]["cc_pagerank"] == pytest.approx(0.0042)

        # Edit events + followup + clean_only filtering
        e_clean = store.insert_edit_event(
            {
                "url": "https://rival.com/guide",
                "niche": "heavy_civil",
                "search": "heavy civil software",
                "before_version_id": v1_id,
                "after_version_id": v2_id,
                "t1_date": "2026-11-01",
                "edit_detected_date": "2026-11-10",
                "rank_before": 9.0,
                "in_core_update_window": 0,
                "diff_features": {"word_delta": 120},
                "edit_category": "content_expansion",
            }
        )
        store.insert_edit_event(
            {
                "url": "https://rival.com/guide",
                "niche": "heavy_civil",
                "before_version_id": v1_id,
                "after_version_id": thin_id,  # quarantined
                "in_core_update_window": 0,
            }
        )
        store.insert_edit_event(
            {
                "url": "https://rival.com/guide",
                "niche": "heavy_civil",
                "before_version_id": v1_id,
                "after_version_id": v2_id,
                "in_core_update_window": 1,  # core update confounded
            }
        )
        store.update_edit_event_followup(e_clean, rank_after=5.0, rank_after_28d=4.0, t3_28d_date="2026-12-08")
        clean_edits = store.list_edit_events(niche="heavy_civil", clean_only=True)
        assert len(clean_edits) == 1
        assert clean_edits[0]["id"] == e_clean
        assert clean_edits[0]["rank_after"] == 5.0
        assert clean_edits[0]["rank_after_28d"] == 4.0
        assert clean_edits[0]["t3_28d_date"] == "2026-12-08"
        assert clean_edits[0]["diff_features"] == {"word_delta": 120}

        all_edits = store.list_edit_events(niche="heavy_civil", clean_only=False)
        assert len(all_edits) == 3

        summary = store.stats(niche="heavy_civil")
        assert summary["page_versions"] == 4
        assert summary["clean_versions"] == 3
        assert summary["quarantine_counts"]["thin"] == 1
        assert summary["unique_clean_urls"] == 2
        assert summary["edges"] == 1
        assert summary["domains"] == 1
        assert summary["edit_events"] == 3
    finally:
        store.close()


def test_compress_html_zlib_fallback_round_trip(monkeypatch: pytest.MonkeyPatch):
    sample = "<html><body><p>Compression check</p></body></html>"
    monkeypatch.setattr(web_store, "zstd", None)
    blob = compress_html(sample)
    assert not blob.startswith(b"\x28\xb5\x2f\xfd")
    assert decompress_html(blob) == sample


def test_web_store_thread_safety(tmp_path: Path):
    store = WebStore(tmp_path / "threaded.db")
    html = _clean_article_html()
    errors: list[Exception] = []

    def worker(idx: int) -> None:
        try:
            res = clean_and_classify_html(f"https://site{idx}.example/page", html)
            store.insert_page_version(res, niche="civil", snapshot_id="s1", captured_at="2026-11-10T00:00:00Z")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    try:
        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not errors
        assert store.stats(niche="civil")["page_versions"] == 8
    finally:
        store.close()


# ---------------------------------------------------------------------------
# R2Archive: zstd Parquet shard round-trip & dry-run / mocked boto3 sync
# ---------------------------------------------------------------------------


def test_r2_config_from_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("RANKSIM_R2_BUCKET", "ranksim-archive")
    monkeypatch.setenv("RANKSIM_R2_ENDPOINT", "https://acct.r2.cloudflarestorage.com")
    monkeypatch.setenv("RANKSIM_R2_ACCESS_KEY_ID", "r2-key")
    monkeypatch.setenv("RANKSIM_R2_SECRET_ACCESS_KEY", "r2-secret")
    cfg = R2Config.from_env(local_mirror_dir=tmp_path / "shards")
    assert cfg.bucket == "ranksim-archive"
    assert cfg.endpoint == "https://acct.r2.cloudflarestorage.com"
    assert cfg.access_key_id == "r2-key"
    assert cfg.secret_access_key == "r2-secret"
    assert cfg.is_configured is True


def test_r2_archive_round_trip_and_sync_with_mocked_boto3(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RANKSIM_R2_BUCKET", "ranksim-test-bucket")
    monkeypatch.setenv("RANKSIM_R2_ENDPOINT", "https://r2.example.invalid")
    monkeypatch.setenv("RANKSIM_R2_ACCESS_KEY_ID", "test-key")
    monkeypatch.setenv("RANKSIM_R2_SECRET_ACCESS_KEY", "test-secret")

    uploaded_objects: dict[tuple[str, str], bytes] = {}

    def fake_put_object(*, Bucket: str, Key: str, Body: bytes, **_kwargs):
        uploaded_objects[(Bucket, Key)] = Body
        return {"ETag": '"mock"'}

    def fake_get_object(*, Bucket: str, Key: str):
        return {"Body": io.BytesIO(uploaded_objects[(Bucket, Key)])}

    fake_s3 = MagicMock()
    fake_s3.put_object.side_effect = fake_put_object
    fake_s3.get_object.side_effect = fake_get_object

    fake_boto3 = MagicMock()
    fake_boto3.client.return_value = fake_s3
    monkeypatch.setattr(r2_archive, "boto3", fake_boto3)

    store = WebStore(tmp_path / "web.db")
    try:
        html_a = _clean_article_html()
        html_b = _clean_article_html(body_paragraphs=["Another distinct earthwork scheduling page with concrete specs. " * 12])
        html_c = _clean_article_html(body_paragraphs=["Third distinct heavy civil estimating software comparison page. " * 12])

        id_a = store.insert_page_version(
            clean_and_classify_html("https://a.example/one", html_a),
            niche="heavy_civil",
            snapshot_id="snap-1",
            captured_at="2026-11-10T09:00:00Z",
            raw_html=html_a,
        )
        id_b = store.insert_page_version(
            clean_and_classify_html("https://b.example/two", html_b),
            niche="heavy_civil",
            snapshot_id="snap-1",
            captured_at="2026-11-10T09:05:00Z",
            raw_html=html_b,
        )
        id_c = store.insert_page_version(
            clean_and_classify_html("https://c.example/three", html_c),
            niche="heavy_civil",
            snapshot_id="snap-1",
            captured_at="2026-11-10T09:10:00Z",
            raw_html=html_c,
        )

        archive = R2Archive(R2Config.from_env(local_mirror_dir=tmp_path / "r2_mirror"))

        # 1. Dry-run sync must NOT upload and must leave store rows untouched.
        dry_summary = archive.sync_store_versions_to_r2(store, niche="heavy_civil", batch_size=2, dry_run=True)
        assert dry_summary["dry_run"] is True
        assert dry_summary["pending_rows"] == 3
        assert dry_summary["planned_shards"] == 2
        assert dry_summary["synced_rows"] == 0
        assert fake_s3.put_object.call_count == 0
        assert store.get_version(id_a)["r2_shard_uri"] is None
        assert store.get_version(id_a)["raw_html_zstd"] is not None

        # 2. Real sync with batch_size=2 produces 2 zstd Parquet shards and uploads both.
        sync_summary = archive.sync_store_versions_to_r2(store, niche="heavy_civil", batch_size=2, dry_run=False)
        assert sync_summary["dry_run"] is False
        assert sync_summary["synced_rows"] == 3
        assert sync_summary["shards_written"] == 2
        assert sync_summary["uploaded_shards"] == 2
        assert fake_s3.put_object.call_count == 2
        assert store.stats(niche="heavy_civil")["inline_html_pending_r2"] == 0
        assert store.stats(niche="heavy_civil")["r2_shards"] == 2

        row_a = store.get_version(id_a)
        row_b = store.get_version(id_b)
        row_c = store.get_version(id_c)
        assert row_a["r2_shard_uri"].startswith("s3://ranksim-test-bucket/html/heavy_civil/2026-11-10/shard-0001.parquet")
        assert row_a["shard_row_offset"] == 0
        assert row_b["shard_row_offset"] == 1
        assert row_c["r2_shard_uri"].endswith("shard-0002.parquet")
        assert row_c["shard_row_offset"] == 0
        assert row_a["raw_html_zstd"] is None

        # Verify Parquet file uses zstd compression.
        local_shard_1 = Path(sync_summary["shards"][0]["local_path"])
        meta = pq.read_metadata(str(local_shard_1))
        assert meta.row_group(0).column(0).compression.upper() == "ZSTD"

        # Round-trip read from local mirror.
        rec_b = archive.read_html_from_shard(row_b["r2_shard_uri"], row_b["shard_row_offset"])
        assert rec_b["url"] == "https://b.example/two"
        assert rec_b["raw_html"] == html_b

        # Remove local mirror file and verify fallback read from mocked R2 S3!
        local_shard_1.unlink()
        rec_a = archive.read_html_from_shard(row_a["r2_shard_uri"], row_a["shard_row_offset"])
        assert rec_a["url"] == "https://a.example/one"
        assert rec_a["raw_html"] == html_a
        assert fake_s3.get_object.call_count == 1
    finally:
        store.close()
