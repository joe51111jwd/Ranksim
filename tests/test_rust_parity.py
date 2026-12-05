"""Parity tests locking compiled Rust (`ranksim_core`) to pure-Python fallbacks.

Runs every hot working-layer function under BOTH Rust and `RANKSIM_DISABLE_RUST=1`
and asserts exact (or 1e-12 float) agreement. When `ranksim_core` is not built in
the current environment, the Rust-specific assertions skip cleanly while the
fallback tests still run.
"""

from __future__ import annotations

import math
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from aeo._rust import backend_info, get_rust_core, rust_enabled
from aeo.crawl.chunk import chunk_sections
from aeo.crawl.extract import extract_html
from aeo.crawl.rust_fetch import fetch_urls_auto, fetch_urls_rust, rust_crawler_available
from aeo.rank.bm25 import bm25_rank, bm25_scores
from aeo.rank.hybrid import RankedDoc, vector_rank
from aeo.rank.rrf import reciprocal_rank_fusion
from aeo.rank.vectors import cosine, format_vector_literal, hash_embed, l2_normalize
from aeo.ranksim.bm25f import bm25f_scores
from aeo.ranksim.features import (
    PageDoc,
    _content_effort,
    _originality,
    _readability,
    _site_focus,
    topic_coverage,
)
from aeo.ranksim.graph import domain_pagerank, pagerank
from aeo.ranksim.linkgraph import extract_anchors
from aeo.textutil import normalize_space, salient_terms, tokenize, tokenize_for_search, word_count

SAMPLE_HTML = """<!doctype html>
<html>
<head>
  <title>Best Emergency Plumbing Software | Northwind</title>
  <meta name="description" content="Dispatch and job costing for plumbing crews.">
  <link rel="canonical" href="/plumbing-software#top">
  <meta property="article:modified_time" content="2026-11-15">
  <script type="application/ld+json">
    {"@context": "https://schema.org", "@type": "Article", "datePublished": "2026-10-01", "headline": "Plumbing Guide"}
  </script>
</head>
<body>
  <nav><a href="/nav-ignored">Navigation menu item</a></nav>
  <main>
    <h1>Emergency Plumbing Dispatch Software</h1>
    <p>Field crews need fast dispatch, invoicing, and job costing on mobile.</p>
    <h2>Pricing and Setup</h2>
    <ul>
      <li>Transparent monthly pricing for 5 to 50 trucks.</li>
      <li>QuickBooks sync out of the box.</li>
    </ul>
    <p>Compare <a href="/compare/servicetitan#pricing">ServiceTitan alternatives</a> and
       <a href="https://rival.example/guide/">industry guides</a>.</p>
  </main>
  <footer>Copyright 2026 Footer noise</footer>
</body>
</html>"""


def _run_both(monkeypatch, fn):
    """Execute ``fn()`` under Rust and under pure Python and return ``(rust_val, py_val)``."""
    monkeypatch.delenv("RANKSIM_DISABLE_RUST", raising=False)
    rust_val = fn()
    monkeypatch.setenv("RANKSIM_DISABLE_RUST", "1")
    py_val = fn()
    return rust_val, py_val


def test_disable_rust_env_toggle(monkeypatch):
    monkeypatch.setenv("RANKSIM_DISABLE_RUST", "1")
    assert not rust_enabled()
    assert backend_info()["backend"] == "python"
    assert backend_info()["reason"] == "disabled_by_env"


@pytest.mark.skipif(get_rust_core() is None, reason="ranksim_core Rust extension not built")
def test_rust_backend_active(monkeypatch):
    monkeypatch.delenv("RANKSIM_DISABLE_RUST", raising=False)
    info = backend_info()
    assert info["backend"] == "rust"
    assert info["crate"] == "ranksim-core"


@pytest.mark.skipif(get_rust_core() is None, reason="ranksim_core Rust extension not built")
def test_textutil_parity(monkeypatch):
    samples = [
        "The quick brown fox jumps over 12 lazy dogs in 2026!",
        "HCSS HeavyJob vs. SmartCrew — All-in-One Dirtwork Software (20-50 employees)",
        "   multiple\t\tspaces\nand   lines  ",
        "",
        "a I to of the",
    ]
    for sample in samples:
        for fn in (tokenize, tokenize_for_search, salient_terms, word_count, normalize_space):
            r, p = _run_both(monkeypatch, lambda s=sample, f=fn: f(s))
            assert r == p, f"Mismatch for {fn.__name__}({sample!r}): {r!r} != {p!r}"


@pytest.mark.skipif(get_rust_core() is None, reason="ranksim_core Rust extension not built")
def test_bm25_and_bm25f_parity(monkeypatch):
    docs = [
        "emergency plumbing dispatch software for small contractors and technicians",
        "hvac maintenance scheduling and billing platform",
        "plumbing service software with mobile dispatch and plumbing invoices",
        "",
        "unrelated bakery sourdough recipe",
    ]
    ids = [f"d{i}" for i in range(len(docs))]
    r_scores, p_scores = _run_both(monkeypatch, lambda: bm25_scores("plumbing dispatch software", docs))
    assert len(r_scores) == len(p_scores)
    for rs, ps in zip(r_scores, p_scores):
        assert math.isclose(rs, ps, rel_tol=1e-12, abs_tol=1e-12)

    r_rank, p_rank = _run_both(monkeypatch, lambda: bm25_rank("plumbing dispatch software", ids, docs))
    assert r_rank == p_rank

    fielded = [
        {
            "title": "Plumbing Dispatch Software",
            "h1": "Best Plumbing Software",
            "headings": "Dispatch Invoicing",
            "url": "example com plumbing dispatch software",
            "anchor": "plumbing software guide",
            "body": docs[0],
        },
        {
            "title": "HVAC Platform",
            "h1": "HVAC Scheduling",
            "headings": "Billing",
            "url": "example com hvac",
            "anchor": "",
            "body": docs[1],
        },
        {
            "title": "Plumbing Invoicing",
            "h1": "",
            "headings": "Mobile Dispatch",
            "url": "example com plumbing",
            "anchor": "dispatch",
            "body": docs[2],
        },
    ]
    r_f, p_f = _run_both(monkeypatch, lambda: bm25f_scores("plumbing dispatch software", fielded))
    for rs, ps in zip(r_f, p_f):
        assert math.isclose(rs, ps, rel_tol=1e-12, abs_tol=1e-12)


@pytest.mark.skipif(get_rust_core() is None, reason="ranksim_core Rust extension not built")
def test_vectors_and_rrf_parity(monkeypatch):
    for text in ("Emergency plumbing dispatch software", "roofing estimate app", ""):
        r_vec, p_vec = _run_both(monkeypatch, lambda t=text: hash_embed(t, dim=64))
        assert len(r_vec) == len(p_vec) == 64
        for a, b in zip(r_vec, p_vec):
            assert math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)
        r_lit, p_lit = _run_both(monkeypatch, lambda v=r_vec: format_vector_literal(v))
        assert r_lit == p_lit

    v1 = hash_embed("plumbing dispatch")
    v2 = hash_embed("plumbing invoicing")
    r_cos, p_cos = _run_both(monkeypatch, lambda: cosine(v1, v2))
    assert math.isclose(r_cos, p_cos, rel_tol=1e-12, abs_tol=1e-12)

    r_norm, p_norm = _run_both(monkeypatch, lambda: l2_normalize([3.0, 4.0, 0.0]))
    for a, b in zip(r_norm, p_norm):
        assert math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)

    ranked_docs = [
        RankedDoc("a", "plumbing dispatch", v1, 0),
        RankedDoc("b", "plumbing invoicing", v2, 1),
        RankedDoc("c", "bakery bread", hash_embed("bakery bread"), 2),
    ]
    r_vr, p_vr = _run_both(monkeypatch, lambda: vector_rank(v1, ranked_docs))
    assert r_vr == p_vr

    rankings = [["d1", "d2", "d1", "d3"], ["d3", "d2", "d4"], []]
    r_rrf, p_rrf = _run_both(monkeypatch, lambda: reciprocal_rank_fusion(rankings, k=60))
    assert [i for i, _ in r_rrf] == [i for i, _ in p_rrf]
    for (_, rs), (_, ps) in zip(r_rrf, p_rrf):
        assert math.isclose(rs, ps, rel_tol=1e-12, abs_tol=1e-12)


@pytest.mark.skipif(get_rust_core() is None, reason="ranksim_core Rust extension not built")
def test_pagerank_parity(monkeypatch):
    edges = [
        ("https://a.example/", "https://b.example/guide"),
        ("https://a.example/", "https://c.example/"),
        ("https://b.example/guide", "https://c.example/"),
        ("https://c.example/", "https://a.example/"),
        ("https://d.example/", "https://c.example/"),
        ("https://a.example/", "https://a.example/"),  # self-loop ignored
    ]
    r_pr, p_pr = _run_both(monkeypatch, lambda: pagerank(edges))
    assert set(r_pr) == set(p_pr)
    for k in r_pr:
        assert math.isclose(r_pr[k], p_pr[k], rel_tol=1e-12, abs_tol=1e-12)

    r_dpr, p_dpr = _run_both(monkeypatch, lambda: domain_pagerank(edges))
    assert set(r_dpr) == set(p_dpr)
    for k in r_dpr:
        assert math.isclose(r_dpr[k], p_dpr[k], rel_tol=1e-12, abs_tol=1e-12)


@pytest.mark.skipif(get_rust_core() is None, reason="ranksim_core Rust extension not built")
def test_html_anchors_and_chunking_parity(monkeypatch):
    base = "https://northwind.example/plumbing-software"
    r_ext, p_ext = _run_both(monkeypatch, lambda: extract_html(SAMPLE_HTML, base))
    assert r_ext.title == p_ext.title
    assert r_ext.meta_description == p_ext.meta_description
    assert r_ext.canonical == p_ext.canonical
    assert r_ext.h1 == p_ext.h1
    assert r_ext.headings == p_ext.headings
    assert r_ext.schema_objects == p_ext.schema_objects
    assert r_ext.links == p_ext.links
    assert r_ext.published == p_ext.published
    assert r_ext.updated == p_ext.updated
    assert r_ext.word_count == p_ext.word_count
    assert "navigation" not in r_ext.main_text.lower()
    assert "footer noise" not in r_ext.main_text.lower()
    assert "QuickBooks" in r_ext.main_text

    r_anc, p_anc = _run_both(monkeypatch, lambda: extract_anchors(SAMPLE_HTML, base))
    assert r_anc == p_anc

    sections = [("Intro", "word " * 300), ("Pricing", "short line")]
    r_ch, p_ch = _run_both(monkeypatch, lambda: chunk_sections(sections, max_chars=180, overlap=25, limit=20))
    assert r_ch == p_ch


@pytest.mark.skipif(get_rust_core() is None, reason="ranksim_core Rust extension not built")
def test_feature_helper_parity_in_rust_core():
    rust = get_rust_core()
    assert rust is not None
    pages = [
        PageDoc(
            url="https://a.example/plumbing",
            title="Plumbing dispatch software",
            h1="Best plumbing dispatch",
            body="Plumbing crews schedule jobs and send invoices quickly. Mobile apps help technicians.",
            word_count=12,
        ),
        PageDoc(
            url="https://a.example/hvac",
            title="HVAC dispatch software",
            h1="HVAC maintenance",
            body="Plumbing crews schedule jobs and manage HVAC routes across the city.",
            word_count=12,
        ),
        PageDoc(
            url="https://b.example/roofing",
            title="Roofing estimating tool",
            h1="Roofing estimates",
            body="Roofing contractors measure roofs from aerial imagery and create fast proposals.",
            word_count=12,
        ),
    ]
    orig_texts = [f"{p.title} {p.h1} {p.body[:2500]}" for p in pages]
    py_orig = _originality(pages)
    rust_orig = rust.originality_scores(orig_texts)
    for a, b in zip(rust_orig, py_orig):
        assert math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)

    focus_texts = [f"{p.title} {p.h1} {p.body[:800]}" for p in pages]
    domains = ["a.example", "a.example", "b.example"]
    py_focus, py_radius = _site_focus(pages)
    rust_focus, rust_radius = rust.site_focus_scores(domains, focus_texts, 64)
    for a, b in zip(rust_focus, py_focus):
        assert math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)
    for a, b in zip(rust_radius, py_radius):
        assert math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)

    for page in pages:
        assert math.isclose(rust.readability_score(page.body), _readability(page.body), rel_tol=1e-12)
        assert math.isclose(
            rust.content_effort_score(page.body, page.word_count),
            _content_effort(page),
            rel_tol=1e-12,
        )
        peer_texts = [f"{peer.title} {peer.h1}" for peer in pages if peer.url != page.url]
        page_text = f"{page.title} {page.h1} {page.headings} {page.body[:4000]}"
        assert math.isclose(
            rust.topic_coverage_score("plumbing dispatch software", page_text, peer_texts),
            topic_coverage("plumbing dispatch software", page, pages),
            rel_tol=1e-12,
        )


@pytest.mark.skipif(not rust_crawler_available(), reason="ranksim-crawl Rust binary not built")
def test_rust_crawler_end_to_end_local_http():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A002
            return

        def do_GET(self):  # noqa: N802
            if self.path == "/robots.txt":
                body = b"User-agent: *\nDisallow: /private\n"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/page":
                body = b"<html><head><title>Rust Crawled</title></head><body><h1>Hello</h1><p>Fast async fetch.</p></body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        records = fetch_urls_rust(
            [f"{base}/page", f"{base}/private"],
            user_agent="RanksimTest/0.1",
            concurrency=4,
            delay_seconds=0.0,
            allow_private=True,
            respect_robots=True,
            extract=True,
        )
        assert len(records) == 2
        ok, blocked = records
        assert ok["status_code"] == 200
        assert ok["blocked"] is False
        assert ok["extracted"]["title"] == "Rust Crawled"
        assert ok["extracted"]["h1"] == "Hello"
        assert blocked["blocked"] is True
        assert blocked["robots_status"] == "disallowed"

        # Auto wrapper uses Rust when built
        auto_records = fetch_urls_auto(
            [f"{base}/page"],
            user_agent="RanksimTest/0.1",
            allow_private=True,
            delay_seconds=0.0,
        )
        assert len(auto_records) == 1
        assert auto_records[0]["status_code"] == 200
    finally:
        server.shutdown()
        server.server_close()
