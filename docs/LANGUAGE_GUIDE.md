# Ranksim Language & Architecture Guide

> **Authoritative Engineering Policy:** Applies to all human engineers and AI coding agents (Claude Code, Cursor, Codex, Grok Bot, Copilot) contributing to `joe51111jwd/Ranksim`.

Ranksim uses a **two-backend + UI** architecture:

- **Rust** (`rust/`) owns the **working layer**: crawling, HTML/anchor parsing, tokenization, lexical & vector retrieval math, graph algorithms, passage chunking, and bulk text/feature hot paths.
- **Python** (`src/aeo/`) owns **ML, statistical evaluation, and orchestration**: LightGBM LambdaMART, TreeSHAP attribution, query/family cross-validation, calibration, forecast pipelines (`forecast/`), LLM/SERP API adapters, FastAPI JSON endpoints, and database/storage glue.
- **TypeScript** owns **interactive browser UIs** (dashboards, Category Web `/web` explorer, draft/diff editors).
- **Go** is **not used by default** — Rust is Ranksim's single systems language so crawling and Python FFI share one implementation.

---

## 1. Decision Tree

```mermaid
flowchart TD
    A["New feature or refactor"] --> B{"Is it an interactive browser UI\n(graph canvas, dashboard, rich editor)?"}
    B -- Yes --> TS["TypeScript\n(consumes FastAPI JSON APIs)"]
    B -- No --> C{"Is it ML training/eval, calibration,\nLLM/SERP API calls, FastAPI routing,\nor SQLAlchemy/DuckDB/R2 glue?"}
    C -- Yes --> PY["Python (src/aeo/)"]
    C -- No --> D{"Does it loop over >= 1,000 docs/tokens/edges,\nparse HTML/sitemaps, or crawl URLs concurrently?"}
    D -- Yes --> RS["Rust (rust/ranksim-core/ or rust/ranksim-crawler/)\n+ PyO3 binding + Python fallback + parity test"]
    D -- No --> E{"Standalone ops/infra daemon\nwith ZERO Python FFI or parser sharing?"}
    E -- Yes --> GO["Go (exceptional; justify in DECISIONS.md)"]
    E -- No --> PY
```

---

## 2. Subsystem Ownership Matrix

| Subsystem | Owner | Canonical Paths | Notes |
| --- | --- | --- | --- |
| **Text normalization & tokenization** | **Rust** (`ranksim_core`) + Python fallback | `rust/ranksim-core/`, `src/aeo/textutil.py` | Regex-free/fast tokenization, stopword filtering, `salient_terms`, `word_count`, `normalize_space`. |
| **Stage-1 retrieval & lexical scoring** | **Rust** (`ranksim_core`) + Python fallback | `rust/ranksim-core/`, `src/aeo/rank/bm25.py`, `src/aeo/ranksim/bm25f.py` | Okapi BM25 and multi-field BM25F (`title`, `h1`, `headings`, `url`, `anchor`, `body`). |
| **Hashing embeddings, cosine & RRF** | **Rust** (`ranksim_core`) + Python fallback | `rust/ranksim-core/`, `src/aeo/rank/vectors.py`, `src/aeo/rank/hybrid.py`, `src/aeo/rank/rrf.py` | SHA-256 feature hashing, L2 normalization, cosine similarity, `vector_rank`, Reciprocal Rank Fusion. |
| **HTML, schema & anchor extraction** | **Rust** (`ranksim_core`, `scraper`) + Python fallback | `rust/ranksim-core/`, `src/aeo/crawl/extract.py`, `src/aeo/crawl/chunk.py`, `src/aeo/ranksim/linkgraph.py` | Title, meta description, canonical, headings, JSON-LD dates/objects, links, anchors, passage chunking. |
| **Link graph & PageRank math** | **Rust** (`ranksim_core`) + Python fallback | `rust/ranksim-core/`, `src/aeo/ranksim/graph.py` | URL-level `pagerank` and `domain_pagerank` power iteration. |
| **Text feature hot paths** | **Rust** (`ranksim_core`) + `features.py` *(post-PR #12 wiring)* | `rust/ranksim-core/`, `src/aeo/ranksim/features.py` | `originality_scores` (corpus $O(N)$ trigram frequency), `site_focus_scores`, `readability_score`, `content_effort_score`, `topic_coverage_score`. |
| **High-concurrency polite crawler** | **Rust** (`ranksim-crawler` / `ranksim-crawl`) | `rust/ranksim-crawler/`, `src/aeo/crawl/rust_fetch.py` | Async `tokio` + `reqwest` (`rustls`), SSRF IP/DNS guards, `robots.txt` rules, per-host politeness, optional inline extraction. |
| **ML ranker & attribution** | **Python** | `src/aeo/ranksim/lambdamart.py`, `src/aeo/ranksim/attribution.py`, `src/aeo/ranksim/confidence.py` | LightGBM `lambdarank`, monotone constraints, thin-page gate, TreeSHAP explanations, calibrated pair gaps. |
| **Road-to-90% forecast engine & evals** | **Python** | `src/aeo/ranksim/forecast/` (`feature/preindex-site-board`), `evals/` | Clean Reader, hash-chained scoreboard, trust/placement/updater models, statistical metrics (`metrics.py`, `noise.py`). |
| **API, worker & storage orchestration** | **Python** | `src/aeo/api.py`, `src/aeo/main.py`, `src/aeo/worker.py`, `src/aeo/jobs.py`, `src/aeo/db.py`, `src/aeo/models.py`, `src/aeo/ranksim/serve.py` | FastAPI + OpenAPI `/docs`, Postgres (`pgvector`) / SQLite (`FTS5`) / DuckDB / Parquet / R2 orchestration. |
| **External SERP, LLM & JS rendering** | **Python** | `src/aeo/providers/`, `src/aeo/ranksim/llm.py`, `src/aeo/crawl/jsrender.py` | DataForSEO, Brave, Serper, SerpAPI, OpenRouter, OpenAI, Anthropic, Playwright optional JS rendering. |
| **Interactive product frontend** | **TypeScript** | Future `/web` & dashboard frontend consuming JSON APIs (`GET /api/web.json`, `/v1/*`) | Canvas/WebGL Category Web explorer, dashboards, draft editors. Never build large new UIs as Python HTML f-strings. |

---

## 3. Language Rules with Concrete Codebase Examples

### Write in Rust when...

Choose **Rust** (`rust/ranksim-core/` or `rust/ranksim-crawler/`) whenever code does CPU-heavy work or high-concurrency network/archive I/O inside the working layer:

- **Category Web crawling & graph building (`plumbing` / `roofing` / `hvac`, 5,000+ searches):** Crawling 300–500 pages/host with `robots.txt`, SSRF IP checks, sitemap traversal, `internal_body` vs. `internal_nav` anchor extraction, and multi-layer PageRank belongs in `rust/ranksim-crawler/` + `rust/ranksim-core/`, not sequential Python `httpx` + `BeautifulSoup` loops.
- **High-volume lexical scoring & feature extraction:** Scoring hundreds or thousands of candidate pages with `bm25_scores`, `bm25f_scores`, `hash_embed`, `reciprocal_rank_fusion`, or corpus-wide trigram `originality_scores` ($O(N)$ frequency table in Rust vs. $O(N^2)$ set intersections in Python `_originality`).
- **Bulk HTML parsing, quarantine & diffing:** Extracting main text, schema JSON-LD, dates, links, SimHash64, SHA-256 text hashes, and structural diffs across Wayback CDX `id_` snapshots or Common Crawl WARC shards.
- **Shared native CLI + Python logic:** Keeping URL/robots/HTML extraction logic in `ranksim-core` allows both the standalone `ranksim-crawl` binary and the Python `aeo` package to share one implementation.

### Keep in Python when...

Keep code in **Python** (`src/aeo/`) when it sits in the ML, statistical evaluation, API, or orchestration layer:

- **LightGBM & TreeSHAP:** `lambdamart.py` (`lambdarank` training, query-grouped CV, monotone constraints) and `attribution.py` rely directly on `lightgbm` and Python model objects.
- **Road-to-90% forecast & calibration math:** `src/aeo/ranksim/forecast/` (`feature/preindex-site-board`), `src/aeo/sim/calibrate.py`, `src/aeo/ranksim/metrics.py`, and `src/aeo/ranksim/noise.py` orchestrate experiments, hash-chained manifests, and statistical evaluation.
- **Provider & storage orchestration:** Calling DataForSEO, OpenRouter (`deepseek/deepseek-v4.1-flash-1017`), OpenAI, Anthropic, Brave, Serper, SerpAPI, Playwright (`jsrender.py`), SQLAlchemy (`db.py`, `models.py`), DuckDB/Parquet, or Cloudflare R2 (`boto3`).
- **FastAPI JSON APIs & job queues:** `src/aeo/api.py`, `src/aeo/worker.py`, `src/aeo/jobs.py`, and JSON routes in `src/aeo/ranksim/serve.py`.

### Write in TypeScript when...

Use **TypeScript** for browser-facing interactive UIs:

- **Category Web `/web` explorer:** Interactive 5,000+ node Canvas/WebGL network graph (Sigma.js / Cytoscape.js), layer toggles (`Internal Body`, `Internal Nav`, `Cross-Domain`, `SERP Competition`, `Semantic Clusters`), orphan/mover filters, and node inspector drawer consuming `GET /api/web.json` (see [`docs/CATEGORY_WEB_AND_DATA_PLAN.md`](CATEGORY_WEB_AND_DATA_PLAN.md)).
- **Future product dashboards & draft editors:** Multi-screen A/B diff editors, rank-forecast visualizations, and client workspace views.
- **Anti-pattern warning:** Existing small SSR helpers like `src/aeo/ranksim/demo.py` (`render_page`, `render_space_page`) and `workspace_ui.py` build HTML via Python string concatenation. **Do not** build new large interactive UIs as concatenated Python f-strings — expose clean JSON endpoints in FastAPI and render them in TypeScript.

### When (not) to use Go

- **Default rule: Do not write Go in Ranksim.** Rust already serves as our systems and high-concurrency language (`tokio` + `reqwest` in `ranksim-crawler`, `rayon` + `scraper` in `ranksim-core`). Introducing Go would duplicate HTML parsing, URL normalization, SSRF guards, and BM25/graph types across a third backend language.
- **Only exception:** A completely standalone infrastructure or ops daemon (e.g., an external reverse proxy, tunnel, or metrics sidecar) that has **zero** Python FFI needs and shares **no** parsing, scoring, or crawling domain logic with `ranksim-core`.

---

## 4. PyO3 & FFI Boundary Rules

All Rust-to-Python integrations in `rust/ranksim-core/` and `src/aeo/_rust.py` must follow these four rules:

1. **Batch across the FFI boundary:**
   Pass whole document slices, query batches, or edge lists (`bm25_scores(query, documents)`, `bm25f_scores(query, cleaned_docs)`, `pagerank(edges, damping, iterations)`, `originality_scores(texts)`). **Never** call a `ranksim_core` function inside a tight per-token or per-character Python loop — FFI marshaling overhead will negate Rust's speedup.
2. **Release the GIL on batch compute:**
   Any Rust function iterating over multiple documents, running `rayon` parallel iterators, parsing large HTML pages, or iterating PageRank must release the Python GIL (`py.allow_threads(|| ...)`) so FastAPI endpoints, worker threads, and async tasks stay responsive.
3. **Maintain exact parity + pure-Python fallback:**
   - Every accelerated Python function checks `rust = get_rust_core()` from [`src/aeo/_rust.py`](../src/aeo/_rust.py) and keeps its pure-Python implementation immediately below the fast path.
   - Setting `RANKSIM_DISABLE_RUST=1` (or running in an environment without `ranksim_core` compiled) must pass the full test suite with identical outputs (within `1e-12` floating-point tolerance).
   - Every new binding requires parity tests in [`tests/test_rust_parity.py`](../tests/test_rust_parity.py) testing both backends via `_run_both`.
4. **Preserve dual Cargo builds (`rlib` + PyO3 `cdylib`):**
   Keep `rust/ranksim-core/Cargo.toml` structured with `default = []`, `python = ["dep:pyo3"]`, and `extension-module = ["python", "pyo3/extension-module"]`:
   - `cargo test --manifest-path rust/Cargo.toml` and `ranksim-crawler` build pure Rust without linking `libpython`.
   - `maturin` activates `extension-module` (configured in `rust/ranksim-core/pyproject.toml`) to build the Python `ranksim_core` wheel/extension.

---

## 5. Build, Test, and Benchmark Commands

```bash
# 1. Run pure-Rust unit tests (core + crawler)
cargo test --manifest-path rust/Cargo.toml

# 2. Build release Rust binaries (including `ranksim-crawl`)
cargo build --release --manifest-path rust/Cargo.toml

# 3. Build and install the PyO3 extension (`ranksim_core`) into your active venv
maturin develop --release -m rust/ranksim-core/Cargo.toml

# 4. Verify which backend Python will execute
python -c "from aeo._rust import backend_info; print(backend_info())"

# 5. Run Python test suite with Rust enabled (when built)
pytest

# 6. Run Python test suite forcing pure-Python fallback
RANKSIM_DISABLE_RUST=1 pytest

# 7. Run the Rust vs. pure-Python parity suite
pytest tests/test_rust_parity.py

# 8. Run repeatable Rust vs. Python microbenchmarks (requires built extension)
python scripts/bench_rust.py
```

Measured reference timings on this repo (`python scripts/bench_rust.py`, release build, best of 5 runs):

| Workload | Pure Python | Rust (`ranksim_core`) | Speedup |
| --- | ---: | ---: | ---: |
| `pagerank` (2,000 edges) | 56.97 ms | 1.94 ms | **29.3x** |
| `extract_html` (40 pages) | 302.70 ms | 11.70 ms | **25.9x** |
| `originality_scores` (150 docs) | 66.49 ms | 4.82 ms | **13.8x** |
| `bm25_scores` (400 docs) | 68.07 ms | 5.14 ms | **13.2x** |
| `bm25f_scores` (400 docs) | 85.02 ms | 7.42 ms | **11.5x** |
| `hash_embed` (400 docs, per-doc calls) | 252.81 ms | 59.43 ms | **4.3x** |

---

## 6. Post-Merge Rust Migration Roadmap

To guarantee zero merge conflicts with open PRs (#12 `feature/preindex-site-board` and #13 `agent-framework`), several working-layer candidates were **intentionally deferred** on `feature/rust-working-layer`. Once PR #12 and PR #13 are merged into `main`, migrate these in order:

1. **Wire `src/aeo/ranksim/features.py` to existing `ranksim_core` helpers:**
   `ranksim_core` already implements and parity-tests `originality_scores`, `site_focus_scores`, `readability_score`, `content_effort_score`, and `topic_coverage_score` (see `test_feature_helper_parity_in_rust_core` in [`tests/test_rust_parity.py`](../tests/test_rust_parity.py)). Wire `features.py` (`_originality`, `_site_focus`, `_readability`, `_content_effort`, `topic_coverage`, and batched `raw_features`) onto `ranksim_core` once PR #12's `features.py` edits land.
2. **Route bulk Category Web & sweep crawling onto `ranksim-crawler`:**
   Keep `src/aeo/crawl/fetch.py` (`Crawler`) intact for small single-site AEO tests and synchronous callers, while routing multi-host Category Web niche crawls (5,000-search universes, sitemap + BFS up to 300–500 pages/host) and rolling sweep fetches (`live_web_sweep.py` / `category_web.py`) through `ranksim-crawl` / `src/aeo/crawl/rust_fetch.py`.
3. **HTML hygiene, quarantine, hashing & Wayback/CC edit diffs (`hygiene.py`, `archive_diff.py`):**
   Implement `bot_block` / `soft_404` / `js_shell` / `login_wall` detection, `internal_nav` vs. `internal_body` link splitting, SimHash64, SHA-256 main-text hashing, and structural HTML edit-diff calculation in `rust/ranksim-core/` rather than pure-Python `BeautifulSoup` loops.
4. **Preindex & local indexing pipelines (`src/aeo/indexing.py`, `localindex/`, `preindex*.py`):**
   Move bulk document chunking, tokenization, BM25/vector index serialization, and local preindex scans onto batched `ranksim_core` APIs after PR #12 lands.
5. **Category Web 4-layer graph analytics:**
   Compute weighted internal PageRank (`internal_body` 3x over `internal_nav`), cross-domain inlinks, shortest link depth from homepage, and orphan detection in `rust/ranksim-core/` before passing feature tables to Python LightGBM.
