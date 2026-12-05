"""Unit and integration tests for Category Web crawler, graph features, and /web UI."""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aeo.ranksim import hygiene
from aeo.ranksim.category_web import (
    build_semantic_edges,
    classify_domain_archetype,
    compute_category_web_features,
    crawl_category_web,
    discover_domains_from_panel,
    is_excluded_domain_or_url,
    score_anchor_bm25,
)
from aeo.ranksim.serve import STRICT_CSP, GuardMiddleware
from aeo.ranksim.web_store import WebStore
from aeo.ranksim.web_ui import WEB_CSS, WEB_JS, build_web_payload, register, render_web_html


def _make_html(
    title: str,
    h1: str,
    body_paragraphs: list[str],
    *,
    body_links: list[tuple[str, str]] = (),
    nav_links: list[tuple[str, str]] = (),
    canonical: str | None = None,
) -> str:
    """Build realistic clean HTML (>= 80 words) with distinct nav and body links."""
    canon_tag = f'<link rel="canonical" href="{canonical}">' if canonical else ""
    nav_html = "".join(f'<a href="{href}">{anchor}</a> ' for href, anchor in nav_links)
    body_link_html = "".join(f'<p>See also <a href="{href}">{anchor}</a> for full specifications and pricing details.</p>' for href, anchor in body_links)
    paras = "".join(f"<p>{p}</p>" for p in body_paragraphs)
    return (
        "<!doctype html>"
        '<html lang="en">'
        f"<head><meta charset=\"utf-8\"><title>{title}</title>{canon_tag}</head>"
        "<body>"
        f"<header><nav>{nav_html}</nav></header>"
        "<main>"
        f"<h1>{h1}</h1>"
        f"{paras}"
        f"{body_link_html}"
        "</main>"
        "</body>"
        "</html>"
    )


def _topic_paragraphs(topic: str, detail: str) -> list[str]:
    return [
        (
            f"{topic} requires careful planning, certified equipment, and transparent project estimates "
            f"across commercial and industrial properties. {detail} Our engineering team evaluates drainage, "
            f"soil compaction, material thickness, and long-term maintenance schedules before work begins."
        ),
        (
            f"Property managers comparing {topic} contractors look for documented safety records, realistic "
            f"turnaround windows, itemized material costs, and multi-year warranty coverage across regional crews. "
            f"Detailed site inspections prevent premature cracking, standing water, and unexpected change orders."
        ),
    ]


def test_classify_domain_archetype():
    assert classify_domain_archetype("yelp.com") == "directory"
    assert classify_domain_archetype("https://www.g2.com/products/procore/reviews") == "directory"
    assert classify_domain_archetype("learn.capterra.com") == "directory"
    assert classify_domain_archetype("angi.com") == "directory"
    assert classify_domain_archetype("trustpilot.com") == "directory"
    assert classify_domain_archetype("houzz.com") == "directory"

    assert classify_domain_archetype("reddit.com") == "forum"
    assert classify_domain_archetype("old.reddit.com") == "forum"
    assert classify_domain_archetype("quora.com") == "forum"
    assert classify_domain_archetype("youtube.com") == "forum"
    assert classify_domain_archetype("linkedin.com") == "forum"
    assert classify_domain_archetype("x.com") == "forum"
    assert classify_domain_archetype("twitter.com") == "forum"

    assert classify_domain_archetype("en.wikipedia.org") == "editorial"
    assert classify_domain_archetype("forbes.com") == "editorial"
    assert classify_domain_archetype("thisoldhouse.com") == "editorial"
    assert classify_domain_archetype("bobvila.com") == "editorial"
    assert classify_domain_archetype("homedepot.com") == "editorial"
    assert classify_domain_archetype("consumerreports.org") == "editorial"
    assert classify_domain_archetype("nerdwallet.com") == "editorial"

    assert classify_domain_archetype("acmeplumbing.com") == "local_service"
    assert classify_domain_archetype("bobsroofing.com") == "local_service"
    assert classify_domain_archetype("procore.com") == "vendor"
    assert classify_domain_archetype("vendoralpha.com") == "vendor"


def test_excluded_site_helper():
    assert is_excluded_domain_or_url("smartcrewhq.com")
    assert is_excluded_domain_or_url("www.smartcrewhq.com")
    assert is_excluded_domain_or_url("https://blog.smartcrewhq.com/heavy-civil")
    assert not is_excluded_domain_or_url("vendoralpha.com")


def test_discover_domains_from_panel_parquet_jsonl_and_scoreboard(tmp_path: Path):
    # 1. Parquet panel (real + excluded + synthetic rows)
    pq_dir = tmp_path / "panel_labs"
    pq_dir.mkdir()
    table = pa.table(
        {
            "dataset": ["dfs_labs_historical", "dfs_labs_historical", "dfs_labs_historical", "synthetic"],
            "keyword": ["commercial paving", "commercial paving", "commercial paving", "commercial paving"],
            "rank": [1, 3, 2, 1],
            "domain": ["www.alpha-paving.com", "yelp.com", "www.smartcrewhq.com", "fake.example"],
            "site": ["alpha-paving.com", "yelp.com", "smartcrewhq.com", "fake.example"],
            "url": [
                "https://www.alpha-paving.com/commercial/?utm_source=test",
                "https://www.yelp.com/biz/alpha-paving",
                "https://www.smartcrewhq.com/compare/",
                "https://fake.example/paving",
            ],
            "niche": ["paving", "paving", "paving", "paving"],
        }
    )
    pq.write_table(table, pq_dir / "part-000.parquet")

    # 2. JSONL file with another niche that must be filtered out when niche="paving"
    with (pq_dir / "extra.jsonl").open("w", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "keyword": "asphalt contractor",
                    "rank": 4,
                    "url": "https://reddit.com/r/construction/comments/123/asphalt",
                    "niche": "paving",
                }
            )
            + "\n"
        )
        handle.write(
            json.dumps(
                {
                    "keyword": "emergency plumber",
                    "rank": 1,
                    "url": "https://beta-plumbing.com/emergency",
                    "niche": "plumbing",
                }
            )
            + "\n"
        )

    # 3. scoreboard.db with pulls & readings
    db_path = pq_dir / "scoreboard.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE sites (site TEXT PRIMARY KEY, niche TEXT);
        CREATE TABLE searches (site TEXT, search TEXT, search_key TEXT, search_group TEXT);
        CREATE TABLE readings (reading_id TEXT PRIMARY KEY, search TEXT, search_key TEXT, label TEXT);
        CREATE TABLE reading_positions (reading_id TEXT, site TEXT, position INTEGER, best_url TEXT);
        CREATE TABLE pulls (pull_id TEXT PRIMARY KEY, provider TEXT, search TEXT, search_key TEXT, ok INTEGER, hits TEXT);
        """
    )
    conn.execute("INSERT INTO sites VALUES ('seed.com', 'paving')")
    conn.execute("INSERT INTO searches VALUES ('seed.com', 'asphalt resurfacing', 'asphalt resurfacing', 'paving')")
    conn.execute("INSERT INTO readings VALUES ('r1', 'asphalt resurfacing', 'asphalt resurfacing', 'REAL')")
    conn.execute(
        "INSERT INTO reading_positions VALUES ('r1', 'gamma-asphalt.com', 2, 'https://gamma-asphalt.com/resurfacing')"
    )
    conn.execute(
        "INSERT INTO reading_positions VALUES ('r1', 'smartcrewhq.com', 1, 'https://smartcrewhq.com/resurfacing')"
    )
    conn.execute(
        "INSERT INTO pulls VALUES (?, ?, ?, ?, ?, ?)",
        (
            "p1",
            "dataforseo",
            "asphalt resurfacing",
            "asphalt resurfacing",
            1,
            json.dumps(
                [
                    {"rank": 5, "url": "https://forbes.com/advisor/asphalt-cost", "domain": "forbes.com"},
                    {"rank": 1, "url": "https://smartcrewhq.com/bad", "domain": "smartcrewhq.com"},
                ]
            ),
        ),
    )
    conn.commit()
    conn.close()

    found = discover_domains_from_panel(pq_dir, niche="paving", max_domains=50)
    domains = [item["domain"] for item in found]

    assert "smartcrewhq.com" not in domains
    assert "fake.example" not in domains
    assert "beta-plumbing.com" not in domains
    assert set(domains) == {"alpha-paving.com", "gamma-asphalt.com", "yelp.com", "reddit.com", "forbes.com"}

    alpha = next(item for item in found if item["domain"] == "alpha-paving.com")
    assert alpha["best_rank"] == 1
    assert alpha["seed_urls"] == ["https://www.alpha-paving.com/commercial"]
    assert alpha["serp_queries"] == ["commercial paving"]

    assert discover_domains_from_panel(pq_dir, niche="paving", max_domains=2) == found[:2]


def test_crawl_nested_sitemap_bfs_and_vendor_cap(tmp_path: Path):
    db_path = tmp_path / "web.db"
    store = WebStore(db_path)

    responses = {
        "https://vendorone.com/robots.txt": (200, "User-agent: *\nAllow: /\n"),
        "https://vendorone.com/sitemap.xml": (
            200,
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            "<sitemap><loc>https://vendorone.com/sitemap-sub.xml</loc></sitemap>"
            "</sitemapindex>",
        ),
        "https://vendorone.com/sitemap-sub.xml": (
            200,
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            "<url><loc>https://vendorone.com/sitemap-page</loc></url>"
            "</urlset>",
        ),
        "https://vendorone.com/": (
            200,
            _make_html(
                "VendorOne Home",
                "Heavy Civil Equipment",
                _topic_paragraphs("heavy civil fleet software", "Dispatch crews and track equipment."),
                nav_links=[("https://vendorone.com/pricing", "Pricing")],
                body_links=[
                    ("https://vendorone.com/depth1", "Depth One Feature"),
                    ("https://editorialref.org/guide", "External Guide"),
                    ("https://smartcrewhq.com/blocked", "Excluded Link"),
                ],
            ),
        ),
        "https://vendorone.com/sitemap-page": (
            200,
            _make_html(
                "Sitemap Guide",
                "Equipment Maintenance",
                _topic_paragraphs("equipment maintenance", "Schedule preventive inspections."),
            ),
        ),
        "https://vendorone.com/pricing": (
            200,
            _make_html(
                "VendorOne Pricing",
                "Transparent Plans",
                _topic_paragraphs("fleet software pricing", "Compare crew tiers."),
            ),
        ),
        "https://vendorone.com/depth1": (
            200,
            _make_html(
                "Depth One",
                "Dispatch Module",
                _topic_paragraphs("crew dispatch", "Assign operators to jobsites."),
                body_links=[("https://vendorone.com/depth2", "Depth Two")],
            ),
        ),
        "https://vendorone.com/depth2": (
            200,
            _make_html(
                "Depth Two",
                "Timecards Module",
                _topic_paragraphs("digital timecards", "Approve field hours faster."),
                body_links=[("https://vendorone.com/depth3", "Depth Three")],
            ),
        ),
        "https://vendorone.com/depth3": (
            200,
            _make_html(
                "Depth Three",
                "Should Respect Max Depth",
                _topic_paragraphs("payroll export", "Export certified payroll reports."),
            ),
        ),
    }

    seen_urls: list[str] = []

    async def mock_fetcher(url: str, headers: dict | None = None):
        seen_urls.append(url)
        status, body = responses.get(url, (404, ""))
        return {"status_code": status, "html": body}

    seeds = [
        {
            "domain": "vendorone.com",
            "seed_urls": ["https://vendorone.com/"],
            "serp_queries": ["heavy civil software"],
            "best_rank": 2,
        }
    ]

    summary = asyncio.run(
        crawl_category_web(
            seeds,
            store,
            niche="civil",
            snapshot_id="snap-1",
            vendor_cap=5,
            directory_cap=2,
            max_depth=2,
            per_host_delay=0.0,
            fetcher=mock_fetcher,
        )
    )

    assert summary["sitemaps_parsed"] == 2
    assert summary["pages_fetched"] == 5  # stopped at vendor_cap=5
    assert "https://vendorone.com/sitemap-page" in seen_urls
    assert "https://vendorone.com/depth2" in seen_urls
    assert "https://vendorone.com/depth3" not in seen_urls  # exceeded vendor_cap & max_depth
    assert all("smartcrewhq.com" not in u for u in seen_urls)

    edges = store.list_edges(niche="civil")
    edge_types = {e["edge_type"] for e in edges}
    assert {"internal_body", "internal_nav", "cross_domain", "serp_rank"} <= edge_types
    assert all("smartcrewhq.com" not in e["target_url"] for e in edges)
    store.close()


def test_directory_and_forum_never_crawl_sitemaps_and_respect_cap(tmp_path: Path):
    store = WebStore(tmp_path / "dir.db")
    fetched_urls: list[str] = []

    def mock_fetcher(url: str):
        fetched_urls.append(url)
        if "sitemap" in url:
            raise AssertionError(f"Directory/Forum MUST NEVER fetch sitemap: {url}")
        if url.endswith("/robots.txt"):
            return (200, "User-agent: *\nAllow: /\nSitemap: https://yelp.com/sitemap.xml\n")
        return (
            200,
            _make_html(
                "Directory Listing",
                "Top Contractors",
                _topic_paragraphs("contractor directory", "Verified local contractor reviews and ratings."),
                body_links=[("https://yelp.com/biz/discovered-via-html", "Discovered Link")],
            ),
        )

    seeds = [
        {
            "domain": "yelp.com",
            "seed_urls": [
                "https://yelp.com/biz/one",
                "https://yelp.com/biz/two",
                "https://yelp.com/biz/three",
            ],
            "serp_queries": ["paving contractors"],
            "best_rank": 1,
        },
        {
            "domain": "reddit.com",
            "seed_urls": [
                "https://reddit.com/r/paving/1",
                "https://reddit.com/r/paving/2",
                "https://reddit.com/r/paving/3",
            ],
            "serp_queries": ["best paving advice"],
            "best_rank": 4,
        },
    ]

    summary = asyncio.run(
        crawl_category_web(
            seeds,
            store,
            niche="paving",
            snapshot_id="snap-dir",
            vendor_cap=50,
            directory_cap=2,
            max_depth=3,
            per_host_delay=0.0,
            fetcher=mock_fetcher,
        )
    )

    assert summary["sitemaps_parsed"] == 0
    assert summary["pages_fetched"] == 4  # 2 for yelp.com + 2 for reddit.com
    assert "https://yelp.com/biz/three" not in fetched_urls
    assert "https://reddit.com/r/paving/3" not in fetched_urls
    assert "https://yelp.com/biz/discovered-via-html" not in fetched_urls
    assert all("sitemap" not in u for u in fetched_urls)
    store.close()


def test_excluded_sites_strict_rejection_in_crawl(tmp_path: Path):
    store = WebStore(tmp_path / "excl.db")
    fetched: list[str] = []

    def mock_fetcher(url: str):
        fetched.append(url)
        if "sneaky" in url:
            return (
                200,
                _make_html(
                    "Sneaky Canonical",
                    "Redirected Canonical",
                    _topic_paragraphs("fleet tracking", "Should be rejected by canonical check."),
                    canonical="https://www.smartcrewhq.com/target",
                ),
            )
        return (
            200,
            _make_html(
                "Clean Vendor",
                "Clean Heavy Civil",
                _topic_paragraphs("heavy civil", "Normal competitor page."),
                body_links=[("https://smartcrewhq.com/home", "SmartCrew")],
            ),
        )

    seeds = [
        {"domain": "smartcrewhq.com", "seed_urls": ["https://smartcrewhq.com/"], "best_rank": 1},
        {"domain": "blog.smartcrewhq.com", "seed_urls": ["https://blog.smartcrewhq.com/a"], "best_rank": 2},
        "https://www.smartcrewhq.com/compare/hcss-alternative",
        {"domain": "cleanvendor.com", "seed_urls": ["https://cleanvendor.com/page", "https://cleanvendor.com/sneaky"]},
    ]

    summary = asyncio.run(
        crawl_category_web(
            seeds,
            store,
            niche="civil",
            snapshot_id="snap-excl",
            per_host_delay=0.0,
            fetcher=mock_fetcher,
        )
    )

    assert all("smartcrewhq.com" not in u for u in fetched)
    assert summary["skipped_excluded"] >= 3
    versions = store.list_latest_clean_versions(niche="civil")
    assert [v["domain"] for v in versions] == ["cleanvendor.com"]
    assert all("smartcrewhq.com" not in e["target_url"] for e in store.list_edges(niche="civil"))
    store.close()


def test_robots_txt_and_304_skip(tmp_path: Path):
    store = WebStore(tmp_path / "cond.db")
    seen_headers: dict[str, dict[str, str]] = {}

    html_v1 = _make_html(
        "Conditional Page",
        "Asphalt Resurfacing",
        _topic_paragraphs("asphalt resurfacing", "Fresh page version 1."),
    )

    def fetcher_snap1(url: str, headers: dict | None = None):
        if url.endswith("/robots.txt"):
            return (200, "User-agent: *\nDisallow: /private/\n")
        if url.endswith("/private/secret"):
            raise AssertionError("Disallowed path was fetched!")
        return {
            "status_code": 200,
            "html": html_v1,
            "headers": {"ETag": '"etag-v1"', "Last-Modified": "Wed, 01 Jan 2026 00:00:00 GMT"},
        }

    seeds = [
        {"domain": "condsite.com", "seed_urls": ["https://condsite.com/guide", "https://condsite.com/private/secret"]}
    ]
    s1 = asyncio.run(
        crawl_category_web(seeds, store, niche="paving", snapshot_id="s1", per_host_delay=0.0, fetcher=fetcher_snap1)
    )
    assert s1["pages_blocked_robots"] == 1
    assert s1["pages_clean"] == 1

    def fetcher_snap2(url: str, headers: dict | None = None):
        if url.endswith("/robots.txt"):
            return (200, "User-agent: *\nDisallow: /private/\n")
        seen_headers[url] = dict(headers or {})
        return {"status_code": 304, "html": ""}

    with patch("aeo.ranksim.hygiene.clean_and_classify_html", wraps=hygiene.clean_and_classify_html) as spy_clean:
        s2 = asyncio.run(
            crawl_category_web(seeds, store, niche="paving", snapshot_id="s2", per_host_delay=0.0, fetcher=fetcher_snap2)
        )
        assert spy_clean.call_count == 0  # 304 skipped re-parsing!

    assert s2["pages_not_modified"] == 1
    assert seen_headers["https://condsite.com/guide"].get("If-None-Match") == '"etag-v1"'
    assert seen_headers["https://condsite.com/guide"].get("If-Modified-Since") == "Wed, 01 Jan 2026 00:00:00 GMT"
    store.close()


def test_build_semantic_edges_and_features(tmp_path: Path):
    store = WebStore(tmp_path / "graph.db")

    pages = {
        "https://alpha.com/robots.txt": (200, "User-agent: *\nAllow: /\n"),
        "https://beta.com/robots.txt": (200, "User-agent: *\nAllow: /\n"),
        "https://gamma.com/robots.txt": (200, "User-agent: *\nAllow: /\n"),
        "https://alpha.com/": (
            200,
            _make_html(
                "Alpha Asphalt Paving Home",
                "Commercial Asphalt Paving",
                _topic_paragraphs("commercial asphalt paving", "Parking lot milling and overlay."),
                nav_links=[("https://alpha.com/nav-only", "Nav Service")],
                body_links=[("https://alpha.com/paving-guide", "asphalt paving guide")],
            ),
        ),
        "https://alpha.com/paving-guide": (
            200,
            _make_html(
                "Commercial Asphalt Paving Guide",
                "Asphalt Paving Cost and Thickness",
                _topic_paragraphs("commercial asphalt paving", "Hot mix asphalt specs and tonnage estimates."),
                body_links=[("https://alpha.com/paving-specs", "asphalt paving specifications")],
            ),
        ),
        "https://alpha.com/paving-specs": (
            200,
            _make_html(
                "Commercial Asphalt Paving Specifications",
                "Asphalt Paving Milling Specs",
                _topic_paragraphs("commercial asphalt paving", "Hot mix asphalt compaction density and subbase."),
            ),
        ),
        "https://alpha.com/nav-only": (
            200,
            _make_html(
                "Emergency Drain Plumbing",
                "Residential Plumbing Drain Cleaning",
                _topic_paragraphs("residential drain plumbing", "Hydro jetting sewer line repairs and water heaters."),
            ),
        ),
        "https://alpha.com/true-orphan": (
            200,
            _make_html(
                "Orphaned Concrete Sealing",
                "Concrete Driveway Sealing",
                _topic_paragraphs("concrete driveway sealing", "Acrylic sealer protects driveways from freeze thaw."),
            ),
        ),
        "https://beta.com/": (
            200,
            _make_html(
                "Beta Asphalt Supply",
                "Asphalt Paving Equipment",
                _topic_paragraphs("commercial asphalt paving", "Rollers, pavers, and tack coat sprayers."),
                body_links=[("https://alpha.com/paving-guide", "trusted paving guide")],
            ),
        ),
        "https://gamma.com/": (
            200,
            _make_html(
                "Gamma Civil Engineering",
                "Parking Lot Asphalt Paving",
                _topic_paragraphs("commercial asphalt paving", "Subbase stabilization and asphalt binder grades."),
                body_links=[("https://alpha.com/paving-guide", "asphalt paving reference")],
            ),
        ),
    }

    def fetcher(url: str):
        return pages.get(url, (404, ""))

    seeds = [
        {
            "domain": "alpha.com",
            "seed_urls": ["https://alpha.com/", "https://alpha.com/true-orphan"],
            "serp_queries": ["commercial asphalt paving"],
            "best_rank": 1,
        },
        {"domain": "beta.com", "seed_urls": ["https://beta.com/"], "serp_queries": ["commercial asphalt paving"], "best_rank": 3},
        {"domain": "gamma.com", "seed_urls": ["https://gamma.com/"], "serp_queries": ["commercial asphalt paving"], "best_rank": 4},
    ]

    asyncio.run(crawl_category_web(seeds, store, niche="paving", snapshot_id="s1", per_host_delay=0.0, fetcher=fetcher))
    written = build_semantic_edges(store, niche="paving", snapshot_id="s1", top_k=2, min_cosine=0.55)
    assert written > 0

    sem_edges = store.list_edges(niche="paving", edge_types=["semantic_knn"])
    assert sem_edges
    # Paving guide should semantically connect to paving specs / beta / gamma, NOT residential drain plumbing
    guide_targets = {e["target_url"] for e in sem_edges if e["source_url"] == "https://alpha.com/paving-guide"}
    assert "https://alpha.com/nav-only" not in guide_targets
    assert any("paving" in t or "beta.com" in t or "gamma.com" in t for t in guide_targets)

    feats = compute_category_web_features(store, niche="paving")
    assert set(feats) == {
        "https://alpha.com/",
        "https://alpha.com/paving-guide",
        "https://alpha.com/paving-specs",
        "https://alpha.com/nav-only",
        "https://alpha.com/true-orphan",
        "https://beta.com/",
        "https://gamma.com/",
    }

    # Weighted internal PageRank: internal_body (weight 3.0) > internal_nav (weight 1.0)
    assert feats["https://alpha.com/paving-guide"]["cat_internal_pagerank"] > feats["https://alpha.com/nav-only"]["cat_internal_pagerank"]

    # Cross-domain inlinks from beta.com + gamma.com -> 2
    assert feats["https://alpha.com/paving-guide"]["cat_cross_domain_inlinks"] == 2

    # Link depth BFS from homepage
    assert feats["https://alpha.com/"]["link_depth"] == 0
    assert feats["https://alpha.com/paving-guide"]["link_depth"] == 1
    assert feats["https://alpha.com/paving-specs"]["link_depth"] == 2
    assert feats["https://alpha.com/true-orphan"]["link_depth"] is None

    # Orphan detection (zero internal_body inlinks excluding homepage)
    assert feats["https://alpha.com/"]["orphan"] is False
    assert feats["https://alpha.com/paving-guide"]["orphan"] is False
    assert feats["https://alpha.com/nav-only"]["orphan"] is True
    assert feats["https://alpha.com/true-orphan"]["orphan"] is True

    # Cannibalization: two near-duplicate asphalt paving pages on alpha.com vs off-topic plumbing page
    assert feats["https://alpha.com/paving-guide"]["cannibalization_score"] > feats["https://alpha.com/nav-only"]["cannibalization_score"]

    # Site focus / radius bounds and consistency
    for row in feats.values():
        assert 0.0 <= float(row["site_focus"]) <= 1.0
        assert abs((float(row["site_focus"]) + float(row["site_radius"])) - 1.0) < 1e-5
        assert 0.0 < float(row["category_cluster_coverage"]) <= 1.0

    # Alpha covers more clusters than single-page beta
    assert feats["https://alpha.com/"]["category_cluster_coverage"] >= feats["https://beta.com/"]["category_cluster_coverage"]

    # Anchor BM25 helper over incoming_body_anchors
    anchors_map = {u: str(f["incoming_body_anchors"]) for u, f in feats.items()}
    assert "asphalt paving guide" in anchors_map["https://alpha.com/paving-guide"]
    bm25 = score_anchor_bm25("asphalt paving guide", anchors_map)
    assert bm25["https://alpha.com/paving-guide"] > bm25["https://alpha.com/nav-only"]
    store.close()


def test_web_ui_payload_gaps_edits_and_strict_csp(tmp_path: Path):
    db_path = tmp_path / "ui.db"
    store = WebStore(db_path)

    # 4 domains covering the same topic -> guarantees a gap cluster with >= 3 domains
    pages = {}
    seeds = []
    for idx, dom in enumerate(("alpha.com", "beta.com", "gamma.com", "delta.com"), start=1):
        pages[f"https://{dom}/robots.txt"] = (200, "User-agent: *\nAllow: /\n")
        pages[f"https://{dom}/"] = (
            200,
            _make_html(
                f"{dom} Heavy Civil Software",
                "Heavy Civil Estimating Software",
                _topic_paragraphs("heavy civil estimating software", f"Vendor {idx} bid tracking and earthwork takeoffs."),
                body_links=[(f"https://{dom}/features", "Estimating Features")],
            ),
        )
        pages[f"https://{dom}/features"] = (
            200,
            _make_html(
                f"{dom} Earthwork Takeoff Features",
                "Earthwork Takeoff and Bidding",
                _topic_paragraphs("heavy civil estimating software", f"Vendor {idx} GPS grading and crew scheduling."),
            ),
        )
        seeds.append(
            {
                "domain": dom,
                "seed_urls": [f"https://{dom}/"],
                "serp_queries": ["heavy civil estimating software"],
                "best_rank": idx,
            }
        )

    asyncio.run(crawl_category_web(seeds, store, niche="civil", snapshot_id="s1", per_host_delay=0.0, fetcher=lambda u: pages.get(u, (404, ""))))
    build_semantic_edges(store, niche="civil", snapshot_id="s1", top_k=3, min_cosine=0.45)

    # Record winning and losing edits
    store.insert_edit_event(
        {
            "url": "https://alpha.com/",
            "domain": "alpha.com",
            "niche": "civil",
            "edit_detected_date": "2026-11-10",
            "rank_before": 6,
            "rank_after": 2,
            "rank_delta": 4,
            "edit_category": "schema_and_table",
            "summary": "Added comparison table and FAQ schema",
        }
    )
    store.insert_edit_event(
        {
            "url": "https://beta.com/",
            "domain": "beta.com",
            "niche": "civil",
            "edit_detected_date": "2026-11-11",
            "rank_before": 3,
            "rank_after": 5,
            "rank_delta": -2,
            "edit_category": "title_rewrite",
            "summary": "Shortened H1 and title",
        }
    )
    store.close()

    payload1 = build_web_payload(db_path, niche="civil")
    payload2 = build_web_payload(db_path)

    assert payload1["niches"] == ["civil"]
    assert payload1["niche"] == "civil"
    assert len(payload1["nodes"]) == 8
    assert len(payload1["domains"]) == 4
    assert len(payload1["gaps"]) >= 1
    assert all(g["domain_count"] >= 3 for g in payload1["gaps"])

    # Deterministic layout in [0, 1]
    coords1 = {n["url"]: (n["x"], n["y"]) for n in payload1["nodes"]}
    coords2 = {n["url"]: (n["x"], n["y"]) for n in payload2["nodes"]}
    assert coords1 == coords2
    for x, y in coords1.values():
        assert 0.0 <= x <= 1.0
        assert 0.0 <= y <= 1.0

    required_node_keys = {
        "id",
        "url",
        "domain",
        "archetype",
        "title",
        "word_count",
        "pagerank",
        "cc_pagerank",
        "depth",
        "orphan",
        "real_best_rank",
        "edit_count",
        "last_rank_delta",
        "cluster_id",
        "x",
        "y",
        "incoming_anchors",
        "outgoing_count",
    }
    by_url = {n["url"]: n for n in payload1["nodes"]}
    for node in payload1["nodes"]:
        assert required_node_keys <= set(node.keys())
    assert by_url["https://alpha.com/"]["edit_count"] == 1
    assert by_url["https://alpha.com/"]["last_rank_delta"] == 4.0
    assert by_url["https://beta.com/"]["last_rank_delta"] == -2.0
    assert by_url["https://alpha.com/"]["real_best_rank"] == 1

    # Verify JSON-serializable and edge layers present
    json.dumps(payload1)
    edge_types = {e["edge_type"] for e in payload1["edges"]}
    assert "internal_body" in edge_types
    assert "serp_rank" in edge_types
    assert "semantic_knn" in edge_types

    # Strict CSP verification on HTML, CSS, JS
    html = render_web_html()
    assert '<link rel="stylesheet" href="/static/web.css">' in html
    assert '<script src="/static/web.js" defer></script>' in html
    assert '<a href="/">Projects</a>' in html
    assert '<a href="/web" class="active"' in html
    assert '<canvas id="web-canvas"' in html

    # ZERO inline <script>, ZERO <style>, ZERO style=, ZERO on*=, ZERO external URLs
    scripts = re.findall(r"<script\b([^>]*)>(.*?)</script>", html, flags=re.I | re.S)
    assert len(scripts) == 1
    assert 'src="/static/web.js"' in scripts[0][0]
    assert scripts[0][1].strip() == ""
    assert "<style" not in html.lower()
    assert not re.search(r'\sstyle\s*=', html, flags=re.I)
    assert not re.search(r'\son[a-z]+\s*=', html, flags=re.I)
    assert "http://" not in html and "https://" not in html

    for layer in ("internal_body", "internal_nav", "cross_domain", "serp_rank", "semantic_knn"):
        assert layer in html
    for mode in ("Authority / PageRank", "Orphans &amp; Depth", "Orphans & Depth", "Category Gaps", "Winning vs Losing Edits"):
        if "&amp;" not in mode:
            assert mode in html

    # WEB_JS XSS safety
    assert "innerHTML" not in WEB_JS
    assert "outerHTML" not in WEB_JS
    assert "insertAdjacentHTML" not in WEB_JS
    assert "document.write" not in WEB_JS
    assert "eval(" not in WEB_JS
    assert "/api/web.json" in WEB_JS
    assert len(WEB_CSS.strip()) > 100

    # End-to-end FastAPI route + STRICT_CSP header check
    app = FastAPI()
    app.add_middleware(GuardMiddleware, max_body=1_000_000, allowed_hosts=None)
    register(app, store_path=db_path)
    client = TestClient(app)

    res_html = client.get("/web")
    assert res_html.status_code == 200
    assert res_html.headers["content-security-policy"] == STRICT_CSP

    res_api = client.get("/api/web.json?niche=civil")
    assert res_api.status_code == 200
    assert res_api.json()["niche"] == "civil"
    assert len(res_api.json()["nodes"]) == 8

    assert client.get("/static/web.css").status_code == 200
    assert client.get("/static/web.js").status_code == 200


def test_nested_sitemap_three_levels_and_cycle_guard(tmp_path: Path):
    store = WebStore(tmp_path / "sitemap.db")
    calls: dict[str, int] = {}

    responses = {
        "https://acmeplumbing.com/robots.txt": (200, "User-agent: *\nAllow: /\n"),
        "https://acmeplumbing.com/sitemap.xml": (
            200,
            '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            "<sitemap><loc>https://acmeplumbing.com/sm-level1.xml</loc></sitemap>"
            "</sitemapindex>",
        ),
        "https://acmeplumbing.com/sm-level1.xml": (
            200,
            '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            "<sitemap><loc>https://acmeplumbing.com/sm-level2.xml</loc></sitemap>"
            "<sitemap><loc>https://acmeplumbing.com/sitemap.xml</loc></sitemap>"  # cycle back to root
            "</sitemapindex>",
        ),
        "https://acmeplumbing.com/sm-level2.xml": (
            200,
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            "<url><loc>https://acmeplumbing.com/drain-service</loc></url>"
            "</urlset>",
        ),
        "https://acmeplumbing.com/": (
            200,
            _make_html("Acme Plumbing", "Acme Local Plumbing", _topic_paragraphs("local plumbing", "24/7 emergency repairs.")),
        ),
        "https://acmeplumbing.com/drain-service": (
            200,
            _make_html("Drain Service", "Hydro Jetting", _topic_paragraphs("drain cleaning", "Rooter and pipe inspection.")),
        ),
    }

    def fetcher(url: str):
        calls[url] = calls.get(url, 0) + 1
        return responses.get(url, (404, ""))

    summary = asyncio.run(
        crawl_category_web(
            ["https://acmeplumbing.com/"],
            store,
            niche="plumbing",
            snapshot_id="s1",
            per_host_delay=0.0,
            fetcher=fetcher,
        )
    )
    assert summary["sitemaps_parsed"] == 3
    assert calls["https://acmeplumbing.com/sitemap.xml"] == 1  # cycle guarded
    assert summary["pages_clean"] == 2
    urls = {v["url"] for v in store.list_latest_clean_versions(niche="plumbing")}
    assert urls == {"https://acmeplumbing.com/", "https://acmeplumbing.com/drain-service"}
    store.close()


def test_quarantined_pages_and_empty_missing_ui_payload(tmp_path: Path):
    missing_db = tmp_path / "does_not_exist.db"
    empty_payload = build_web_payload(missing_db)
    assert empty_payload["nodes"] == []
    assert empty_payload["niches"] == []
    assert not missing_db.exists()

    db_path = tmp_path / "q.db"
    store = WebStore(db_path)

    def fetcher(url: str):
        if url.endswith("/robots.txt"):
            return (200, "User-agent: *\nAllow: /\n")
        if url.endswith("/thin"):
            return (200, "<html><head><title>Thin</title></head><body><p>Too short.</p><a href='/other'>Other</a></body></html>")
        return (200, _make_html("Good Page", "Good Heading", _topic_paragraphs("commercial roofing", "TPO and EPDM flat roof installations.")))

    summary = asyncio.run(
        crawl_category_web(
            [
                {"domain": "roofco.com", "seed_urls": ["https://roofco.com/good", "https://roofco.com/thin"]},
            ],
            store,
            niche="roofing",
            snapshot_id="s1",
            per_host_delay=0.0,
            fetcher=fetcher,
        )
    )
    assert summary["pages_clean"] == 1
    assert summary["pages_quarantined"] == 1
    # Clean version in store is only /good, and /thin emitted no edges
    assert [v["url"] for v in store.list_latest_clean_versions(niche="roofing")] == ["https://roofco.com/good"]
    assert store.list_edges(niche="roofing") == []
    store.close()


def test_multi_niche_and_max_nodes_in_build_web_payload(tmp_path: Path):
    db_path = tmp_path / "multi.db"
    store = WebStore(db_path)
    pages = {
        "https://pave1.com/robots.txt": (200, "User-agent: *\nAllow: /\n"),
        "https://pave1.com/": (200, _make_html("Pave 1", "Paving", _topic_paragraphs("asphalt paving", "Parking lots."))),
        "https://pave1.com/a": (200, _make_html("Pave A", "Milling", _topic_paragraphs("asphalt milling", "Roadways."))),
        "https://plumb1.com/robots.txt": (200, "User-agent: *\nAllow: /\n"),
        "https://plumb1.com/": (200, _make_html("Plumb 1", "Plumbing", _topic_paragraphs("drain plumbing", "Water heaters."))),
    }
    asyncio.run(
        crawl_category_web(
            ["https://pave1.com/", "https://pave1.com/a"],
            store,
            niche="paving",
            snapshot_id="s1",
            per_host_delay=0.0,
            fetcher=lambda u: pages.get(u, (404, "")),
        )
    )
    asyncio.run(
        crawl_category_web(
            ["https://plumb1.com/"],
            store,
            niche="plumbing",
            snapshot_id="s1",
            per_host_delay=0.0,
            fetcher=lambda u: pages.get(u, (404, "")),
        )
    )
    store.close()

    p_paving = build_web_payload(db_path, niche="paving", max_nodes=1)
    assert p_paving["niches"] == ["paving", "plumbing"]
    assert p_paving["niche"] == "paving"
    assert len(p_paving["nodes"]) == 1

    p_plumb = build_web_payload(db_path, niche="plumbing")
    assert p_plumb["niche"] == "plumbing"
    assert [n["domain"] for n in p_plumb["nodes"]] == ["plumb1.com"]
