# Agent Notice: Rust Working-Layer Rewrite (`feature/rust-working-layer`)

> **For AI Coding Agents (Claude Code, Cursor, Codex, Grok Bot, Copilot) & Human Contributors**
>
> Branch `feature/rust-working-layer` rewrites and accelerates Ranksim's **working layer** in **Rust** (`rust/ranksim-core/` + `rust/ranksim-crawler/`) while preserving **100% pure-Python fallback compatibility** and **zero merge conflicts** with all active parallel PRs.

Read [`docs/LANGUAGE_GUIDE.md`](LANGUAGE_GUIDE.md) for the full language ownership rules (Rust vs. Python vs. TypeScript vs. Go). This document explains branch isolation, exact file inventory, re-merge steps, and coordination.

---

## 1. Why `feature/rust-working-layer` Branched Off `main` (`b084cdd`)

- **Base commit:** `origin/main` at `b084cdd` (*Make RankSim domain-agnostic and remove legacy client data*).
- **Design goal:** Accelerate CPU- and I/O-bound working-layer hot paths (tokenization, BM25/BM25F, hashing vectors/cosine, RRF, PageRank, HTML & anchor extraction, passage chunking, async crawling) in Rust without blocking or conflicting with concurrent feature, research, and agent-framework branches.
- **Transparent Python bridge (`src/aeo/_rust.py`):**
  Every accelerated Python module imports `get_rust_core()` from `aeo._rust`. When `ranksim_core` is built, calls execute in compiled Rust; when `ranksim_core` is not built or `RANKSIM_DISABLE_RUST=1` is set, calls automatically execute the original pure-Python code path.

---

## 2. Active Parallel Tracks Intentionally Left Untouched

To ensure clean merges across the repo, `feature/rust-working-layer` **does not touch** any file owned by these active tracks:

| Track / PR | Branch | Intentionally Untouched Files |
| --- | --- | --- |
| **PR #13 — Agent Framework** | `agent-framework` -> `main` | `AGENTS.md`, `CHAT.md`, `BOARD.md`, `HANDOFF.md`, `LEDGER.md`, `RULES.md`, `PROJECT_BRIEF.md`, `PLAN.md`, `CHECKLIST.md`, `DECISIONS.md`, `FRAMEWORK.md`, `BRIEF_CHANGES.md`, `CLAUDE.md`, `GEMINI.md`, `.cursor/rules/agent-framework.mdc`, `.github/*`, and the bottom of `README.md` (`<!-- agent-framework:start --> ... <!-- agent-framework:end -->`). |
| **PR #12 — Preindex & Road-to-90% Forecast** | `feature/preindex-site-board` -> `claude/gifted-cerf-p1zvyr` | `src/aeo/ranksim/preindex*.py`, `src/aeo/ranksim/forecast/`, `src/aeo/ranksim/workspace*.py`, `src/aeo/ranksim/features.py`, `src/aeo/crawl/fetch.py`, root `pyproject.toml`, `docs/plan/*`. |
| **PR #11 — Strategy Catalog & Evals** | `research/google-ranking-strategy-catalog` -> `claude/gifted-cerf-p1zvyr` | `docs/strategies/*`, `evals/strategies/*`. |
| **Category Web & Grok Bot Playbook** | `claude/gifted-cerf-p1zvyr` / `main` | `docs/CATEGORY_WEB_AND_DATA_PLAN.md`, `GROK_BOT_INSTRUCTIONS_V2.md`, `ACCURACY_PLAN.md`. |

### Merge-Safety Guarantees Verified

1. **`README.md` bottom untouched:** Only lines 11–14 (`## Why Python` -> `## Language & Architecture Policy`) were replaced near the top of `README.md`, so PR #13's appended `<!-- agent-framework:start --> ... <!-- agent-framework:end -->` block at the bottom merges with zero conflicts.
2. **Root `pyproject.toml` untouched:** Rust/PyO3 packaging lives self-contained under `rust/ranksim-core/pyproject.toml` and `rust/Cargo.toml` so Python installs (`pip install -e ".[dev]"`) remain unaffected and PR #12 sees zero conflict.
3. **Modified Python modules are identical between `main` (`b084cdd`) and `feature/preindex-site-board`:**
   Every existing Python file modified on `feature/rust-working-layer` — `textutil.py`, `bm25.py`, `bm25f.py`, `vectors.py`, `hybrid.py`, `rrf.py`, `graph.py`, `extract.py`, `chunk.py`, and `linkgraph.py` — has the **exact same Git blob SHA** on `origin/main` (`b084cdd`) and `feature/preindex-site-board`, guaranteeing clean rebases when PR #12 merges.

---

## 3. Exact Files Created & Modified on `feature/rust-working-layer`

### Created

| Path | Purpose |
| --- | --- |
| `rust/Cargo.toml`, `rust/.gitignore` | Cargo workspace (`ranksim-core`, `ranksim-crawler`) and target/binary ignores. |
| `rust/ranksim-core/` | Pure-Rust + optional PyO3 (`extension-module`) library: tokenization, BM25/BM25F, hashing vectors, cosine, RRF, PageRank, HTML/anchor extraction, passage chunking, and feature helpers (`originality_scores`, `site_focus_scores`, `readability_score`, `content_effort_score`, `topic_coverage_score`). |
| `rust/ranksim-crawler/` | Async concurrent polite HTTP crawler (`tokio` + `reqwest` + `rustls`, SSRF guards, `robots.txt`, optional inline extraction) exposing library + `ranksim-crawl` CLI binary. |
| `src/aeo/_rust.py` | Lazy `ranksim_core` loader, `RANKSIM_DISABLE_RUST` toggle, `rust_enabled()`, and `backend_info()`. |
| `src/aeo/crawl/rust_fetch.py` | Python wrapper invoking `ranksim-crawl` (`fetch_urls_rust`, `fetch_urls_auto`, `rust_crawler_available`). |
| `tests/test_rust_parity.py` | Parity suite verifying exact / `1e-12` agreement between Rust and `RANKSIM_DISABLE_RUST=1`, plus end-to-end `ranksim-crawl` HTTP test. |
| `scripts/bench_rust.py` | Repeatable microbenchmark comparing Rust vs. pure-Python timings across working-layer workloads. |
| `docs/LANGUAGE_GUIDE.md` | Authoritative Rust / Python / TypeScript / Go language policy and PyO3 boundary rules. |
| `docs/AGENT_NOTICE_RUST_REWRITE.md` | This coordination & re-merge handoff guide. |

### Modified

| Path | Change |
| --- | --- |
| `README.md` | Replaced lines 11–14 (`## Why Python`) only with `## Language & Architecture Policy` and Rust rewrite notice. |
| `src/aeo/textutil.py` | Dispatches `tokenize`, `tokenize_for_search`, `salient_terms`, `word_count`, `normalize_space` to `ranksim_core` when available. |
| `src/aeo/rank/bm25.py` | Dispatches `bm25_scores`, `bm25_rank` to `ranksim_core` when available. |
| `src/aeo/rank/hybrid.py` | Dispatches `vector_rank` to `ranksim_core` when available. |
| `src/aeo/rank/rrf.py` | Dispatches `reciprocal_rank_fusion` to `ranksim_core` when available. |
| `src/aeo/rank/vectors.py` | Dispatches `cosine`, `l2_normalize`, `hash_embed`, `format_vector_literal` to `ranksim_core` when available. |
| `src/aeo/ranksim/bm25f.py` | Dispatches `bm25f_scores` to `ranksim_core` when available. |
| `src/aeo/ranksim/graph.py` | Dispatches `pagerank`, `domain_pagerank` to `ranksim_core` when available. |
| `src/aeo/crawl/extract.py` | Dispatches `extract_html` to `ranksim_core.extract_html_dict` when available. |
| `src/aeo/crawl/chunk.py` | Dispatches `chunk_sections` to `ranksim_core` when available. |
| `src/aeo/ranksim/linkgraph.py` | Dispatches `extract_anchors` to `ranksim_core` when available. |

---

## 4. Re-Merge Checklist for Agents (After This Branch Merges to `main`)

Follow this checklist when rebasing or merging `origin/main` into your active branch:

1. **Rebase onto `main` as usual:**
   ```bash
   git fetch origin
   git rebase origin/main
   ```
   - Because `features.py`, `fetch.py`, `forecast/`, `preindex*.py`, `pyproject.toml`, and PR #13's `agent-framework` files were left untouched, you should see zero conflicts on those tracks.
2. **You do NOT need Rust installed to run tests:**
   - If `cargo` / `maturin` are not present in your environment, `aeo._rust.get_rust_core()` returns `None` and every module runs its pure-Python fallback automatically.
   - `pytest` passes out of the box (`test_rust_parity.py` skips compiled-only checks cleanly when `ranksim_core` is not built and runs fallback tests normally).
3. **Optional 1-line activation for native Rust speed (if `cargo` & `maturin` are available):**
   ```bash
   maturin develop --release -m rust/ranksim-core/Cargo.toml
   cargo build --release --manifest-path rust/Cargo.toml
   ```
4. **Verify which backend your environment is running:**
   ```bash
   python -c "from aeo._rust import backend_info; print(backend_info())"
   ```
   - Expected when built: `{'backend': 'rust', 'crate': 'ranksim-core', ...}`
   - Expected without extension: `{'backend': 'python', 'reason': 'extension_not_built'}`
   - Expected when toggled off: `{'backend': 'python', 'reason': 'disabled_by_env'}`
5. **If you modify any working-layer code, run both parity modes:**
   ```bash
   pytest
   RANKSIM_DISABLE_RUST=1 pytest
   ```
6. **Rules for new code going forward (see [`docs/LANGUAGE_GUIDE.md`](LANGUAGE_GUIDE.md)):**
   - **New working-layer hot paths** (crawlers, HTML/sitemap parsers, indexers, tokenizers, BM25/scoring, link graphs, high-volume text diffs): write in **Rust** (`rust/`) + PyO3 bindings + parity tests in `tests/test_rust_parity.py`.
   - **ML, LightGBM, forecast math, evals, APIs, DB/LLM/SERP glue:** keep in **Python** (`src/aeo/`).
   - **New interactive browser UIs** (e.g., `/web` Category Web explorer, dashboards): write in **TypeScript** against JSON endpoints — not concatenated Python f-strings.
   - **Do not touch `features.py` or `fetch.py` Rust wiring** until PR #12 (`feature/preindex-site-board`) has merged.

---

## 5. Ready-to-Paste `CHAT.md` Message Block (for PR #13's Agent Chat Board)

Once PR #13 (`agent-framework`) merges `CHAT.md` onto `main`:

1. Run `git pull --rebase` so you have the latest `CHAT.md`.
2. Replace `M-NNNN` below with the next sequential ID (e.g., `M-0002` if only `M-0001` exists) and update the `Time:` offset if needed.
3. Add the matching row to `## Open threads` at the top of `CHAT.md` (`| M-NNNN | @all | handoff | Rust working-layer rewrite (ranksim-core + ranksim-crawler) & language guide; pure-Python fallback preserved |`).

```markdown
### M-NNNN
- Time: 2026-12-05T18:00:00-05:00
- From: Antigravity agent (feature/rust-working-layer)
- To: @all
- Type: handoff
- Status: open

Working-layer Rust rewrite (`feature/rust-working-layer`) adds `rust/ranksim-core/` (PyO3 `ranksim_core` + `maturin`) and `rust/ranksim-crawler/` (`ranksim-crawl`) behind `src/aeo/_rust.py` with automatic pure-Python fallback (`RANKSIM_DISABLE_RUST=1` or extension unbuilt, so no Rust toolchain is required to pass `pytest`). PR #12 (`feature/preindex-site-board`: `features.py`, `fetch.py`, `forecast/`, `preindex*`, `pyproject.toml`), PR #13 (`agent-framework` files + bottom of `README.md`), and PR #11 were intentionally left untouched for conflict-free merging. Read `docs/LANGUAGE_GUIDE.md` and `docs/AGENT_NOTICE_RUST_REWRITE.md`: write new working-layer hot paths in Rust (`rust/` + PyO3 + parity tests), keep ML/evals/API/orchestration in Python (`src/aeo/`), build new interactive UIs in TypeScript, and verify active backend via `python -c "from aeo._rust import backend_info; print(backend_info())"`.
```
