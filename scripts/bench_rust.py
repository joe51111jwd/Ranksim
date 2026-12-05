"""Quick repeatable benchmark comparing compiled Rust (`ranksim_core`) vs pure Python."""

from __future__ import annotations

import os
import time

from aeo._rust import backend_info, get_rust_core
from aeo.crawl.extract import extract_html
from aeo.rank.bm25 import bm25_scores
from aeo.rank.vectors import hash_embed
from aeo.ranksim.bm25f import bm25f_scores
from aeo.ranksim.features import PageDoc, _originality
from aeo.ranksim.graph import pagerank


def _bench(label: str, fn, *, rounds: int = 5) -> float:
    fn()  # warmup
    times = []
    for _ in range(rounds):
        t0 = time.perf_counter()
        fn()
        times.append((time.perf_counter() - t0) * 1000.0)
    return min(times)


def main() -> None:
    if get_rust_core() is None:
        raise SystemExit("ranksim_core is not installed. Run: maturin develop --release -m rust/ranksim-core/Cargo.toml")

    sample_html = (
        "<!doctype html><html><head><title>Best Plumbing Software 2026</title>"
        '<meta name="description" content="Dispatch and estimating for plumbing contractors.">'
        '<link rel="canonical" href="/plumbing-software">'
        "</head><body><nav><a href='/login'>Login</a></nav><main>"
        "<h1>Plumbing Dispatch Software</h1>"
        + "".join(
            f"<h2>Section {i}</h2><p>Emergency plumbing dispatch software helps field crews manage "
            f"scheduling, job costing, invoicing, and <a href='/feature-{i}'>service routes</a>.</p>"
            for i in range(25)
        )
        + "</main><footer>Footer</footer></body></html>"
    )
    docs = [
        f"plumbing dispatch software contractor invoicing scheduling mobile route crew {i} " * 30
        for i in range(400)
    ]
    fielded = [
        {
            "title": f"Plumbing Dispatch Software Guide {i}",
            "h1": f"Best Plumbing Software {i}",
            "headings": "Dispatch Pricing Scheduling Invoicing",
            "url": f"example-{i % 20} com plumbing dispatch software",
            "anchor": "plumbing software alternative",
            "body": docs[i],
        }
        for i in range(400)
    ]
    edges = [(f"https://site{i % 80}.example/p{i}", f"https://site{(i * 7 + 3) % 80}.example/p{(i + 5) % 400}") for i in range(2000)]
    pages = [
        PageDoc(url=f"https://site{i % 20}.example/p{i}", title=f"Title {i}", h1=f"H1 {i}", body=docs[i], word_count=300)
        for i in range(150)
    ]
    orig_texts = [f"{p.title} {p.h1} {p.body[:2500]}" for p in pages]
    rust = get_rust_core()

    cases = [
        ("bm25_scores (400 docs)", lambda: bm25_scores("plumbing dispatch software invoicing", docs)),
        ("bm25f_scores (400 docs)", lambda: bm25f_scores("plumbing dispatch software invoicing", fielded)),
        ("hash_embed (400 docs)", lambda: [hash_embed(d) for d in docs]),
        ("pagerank (2,000 edges)", lambda: pagerank(edges)),
        ("extract_html (40 pages)", lambda: [extract_html(sample_html, "https://northwind.example/p") for _ in range(40)]),
    ]

    print(f"Active extension: {backend_info()}")
    print(f"{'Workload':<30} {'Python (ms)':>12} {'Rust (ms)':>12} {'Speedup':>10}")
    print("-" * 68)
    for label, fn in cases:
        os.environ["RANKSIM_DISABLE_RUST"] = "1"
        py_ms = _bench(label, fn)
        os.environ.pop("RANKSIM_DISABLE_RUST", None)
        rust_ms = _bench(label, fn)
        print(f"{label:<30} {py_ms:>12.2f} {rust_ms:>12.2f} {py_ms / max(rust_ms, 1e-6):>9.1f}x")

    # Also benchmark O(N) Rust originality vs O(N^2) Python originality
    os.environ["RANKSIM_DISABLE_RUST"] = "1"
    py_orig_ms = _bench("originality", lambda: _originality(pages))
    os.environ.pop("RANKSIM_DISABLE_RUST", None)
    rust_orig_ms = _bench("originality", lambda: rust.originality_scores(orig_texts))
    print(f"{'originality (150 docs)':<30} {py_orig_ms:>12.2f} {rust_orig_ms:>12.2f} {py_orig_ms / max(rust_orig_ms, 1e-6):>9.1f}x")


if __name__ == "__main__":
    main()
