# Ranksim

# AEO Simulator

Google SEO ranking is the active track on `main`; the production forecast system lives on `feature/preindex-site-board`. See `docs/accuracy.md`, `docs/CATEGORY_WEB_AND_DATA_PLAN.md`, and `GROK_BOT_INSTRUCTIONS_V2.md`.

A sandbox search and answer engine for answer-engine optimization. You submit a site and the questions you want to win. The service indexes those pages, pulls a competitor set, expands each question into sub-queries, and writes several grounded answers. It then reports how often the submitted domain was cited or mentioned, why a page is losing, and how a draft or re-crawl changes that.

These are sandbox results. `answers_are_official_engine_results` is always `false`. The simulator does not pretend to be ChatGPT, Perplexity, or Google AI Overviews. Log what those products actually did on `POST /v1/calibration` if you want to measure whether the sandbox tracks them.

## Language & Architecture Policy

> [!IMPORTANT]
> **Agent Notice: Rust Working-Layer Rewrite (`feature/rust-working-layer`)**
>
> Ranksim's **working layer** is rewritten and accelerated in **Rust** (`rust/ranksim-core/` + `rust/ranksim-crawler/`), built with `maturin develop --release -m rust/ranksim-core/Cargo.toml` and `cargo build --release --manifest-path rust/Cargo.toml`.
>
> - **Zero-breakage fallback:** Existing Python modules transparently dispatch to `ranksim_core` via `src/aeo/_rust.py` when installed and automatically fall back to pure Python when the extension is absent or when `RANKSIM_DISABLE_RUST=1` is set. **No existing tests, CI jobs, or active branches break on merge.**
> - **Mandatory rule for coding agents:** Implement new working-layer hot paths (crawling, HTML parsing, indexing, tokenization, lexical scoring, graph algorithms, high-volume text diffs) in **Rust** under `rust/` with PyO3 bindings and parity tests (`tests/test_rust_parity.py`) rather than pure-Python loops.
> - Read [`docs/LANGUAGE_GUIDE.md`](docs/LANGUAGE_GUIDE.md) and [`docs/AGENT_NOTICE_RUST_REWRITE.md`](docs/AGENT_NOTICE_RUST_REWRITE.md) before adding or refactoring working-layer code.

| Layer | Language & Location | Owns |
| --- | --- | --- |
| **Working layer** | **Rust** (`rust/ranksim-core/`, `rust/ranksim-crawler/`) | Tokenization (`textutil`), Okapi BM25 & BM25F scoring, hashing vectors/cosine, reciprocal rank fusion, PageRank / link-graph math, HTML & anchor extraction (`scraper`/`html5ever`), passage chunking, trigram originality/feature hot paths, and high-concurrency async polite crawling (`ranksim-crawl`). Exposed to Python via PyO3 (`ranksim_core`) with automatic pure-Python fallback. |
| **ML, evaluation & orchestration** | **Python** (`src/aeo/`) | LightGBM LambdaMART training/inference/TreeSHAP, query/family cross-validation, calibration, statistical evaluation (`forecast/`, `evals/`), LLM/SERP API orchestration, FastAPI JSON API (`/docs` OpenAPI), and SQLAlchemy/Postgres/DuckDB glue. |
| **Web UI / interactive product** | **TypeScript** | Interactive product dashboards, Category Web `/web` explorer, and draft editors (do **not** write large new interactive UIs as concatenated Python f-strings). |
| **Standalone ops daemons** | **Go** *(not needed by default)* | Avoided by default — use Rust for native working-layer crates and crawlers so Ranksim maintains one systems language, not two. Go is only justified for standalone ops/infra daemons with zero Python FFI needs. |

### When to write in Rust vs Python

1. **CPU-bound loops over documents, tokens, links, or HTML (`>= 1,000` items or per-crawl scoring)** -> **Rust** (`rust/ranksim-core/`), exported via PyO3 (`ranksim_core`) with exact Python fallback parity.
2. **High-concurrency crawling, sitemap/robots traversal, or bulk WARC/archive scanning** -> **Rust** (`rust/ranksim-crawler/`, binary `ranksim-crawl`), keeping `robots.txt` and SSRF checks consistent with Python.
3. **ML training, statistical evaluation, API serving, and database/provider orchestration** (LightGBM, TreeSHAP, CV, calibration, FastAPI, SQLAlchemy/Postgres/DuckDB, SERP/LLM adapters) -> **Python** (`src/aeo/`).
4. **Interactive browser UIs** (Category Web `/web` explorer, dashboards, draft editors) -> **TypeScript** backed by JSON endpoints.
5. **Fast native CLI or service sharing Ranksim parsing/scoring logic** -> **Rust** (keep one systems language instead of introducing Go).

### Building & checking the Rust working layer

```bash
maturin develop --release -m rust/ranksim-core/Cargo.toml
cargo build --release --manifest-path rust/Cargo.toml
python -c "from aeo._rust import backend_info; print(backend_info())"
```

## Architecture

```mermaid
flowchart LR
  client[API client] --> api[FastAPI]
  api --> jobs[(jobs table)]
  jobs --> worker[Worker]
  worker --> crawl[Crawler]
  crawl --> pages[(pages and chunks)]
  worker --> search[Search provider]
  search --> pages
  worker --> rank[BM25 plus vectors, fused with RRF]
  pages --> rank
  rank --> llm[LLM provider]
  llm --> scores[Citation share, mentions, diagnostics]
  scores --> client
```

1. **Index.** `POST /v1/simulations` accepts a site URL, an optional sitemap, or pasted HTML. A worker fetches raw HTML (no JavaScript unless Playwright is installed and `render_js` is true), respects `robots.txt`, and stores title, meta description, canonical, headings, main text, JSON-LD, links, and dates. Text is split into passages. SQLite stores them in FTS5. Postgres also stores a `tsvector` and a `pgvector` column.
2. **Competitors.** For each question the search provider returns top results. The Brave adapter (`BRAVE_API_KEY`) returns live URLs, which are fetched and indexed. The mock adapter returns synthetic HTML and labels it `synthetic: true`. If no provider is configured, the run does not invent a SERP.
3. **Fan-out.** The LLM expands the question into sub-queries. The original question is always kept. Each sub-query is retrieved with Okapi BM25 and cosine similarity, then the lists are fused with reciprocal rank fusion (`1 / (60 + rank)`). A second fusion step merges the sub-queries.
4. **Answers.** The LLM writes one grounded answer per run (default 5) using only the fused passages, cited as `[S1]`. Unknown markers are recorded and dropped. Citation share is the fraction of runs whose citations include the submitted domain. Mention rate is the fraction whose prose names the domain or its first label, outside the citation markers.
5. **Diagnostics.** Each question is labeled `likely_cited`, `missing_page`, `weak_page`, `crawl_index_issue`, or `third_parties_dominating`, plus raw-HTML checks: h1, title, meta description, canonical, text present in the raw document, word count, updated date, and an answer-first opening.
6. **A/B.** `POST /v1/questions/{id}/ab` snapshots the current runs, applies a pasted HTML draft or a re-crawl, runs the question again against the same sub-queries and competitor set, and returns the before/after diff.
7. **Calibration.** `POST /v1/calibration` stores an observation you made in a real engine. `GET /v1/calibration/accuracy` scores those rows against the citation share that was on the question at log time. With no rows, accuracy is `null`.

Ranking of a question's in-scope passages (the site plus that question's rivals) is done in process, so SQLite and Postgres produce the same order. The Postgres `embedding vector(N)` column and `tsvector` are written on index so a larger corpus can prefilter later. FTS5 is the SQLite full-text index; Okapi BM25, not the database rank function, is what the tests lock.

Jobs live in the `jobs` table. Postgres workers claim with `FOR UPDATE SKIP LOCKED`. Use one worker with SQLite. `PROCESS_JOBS_INLINE=true` runs jobs inside the API process; do not start a worker as well.

The crawler allows only `http` and `https`, refuses credentials, and blocks private, loopback, and link-local addresses unless `CRAWL_ALLOW_PRIVATE=true`. It also checks resolved addresses before connecting.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
pytest
python examples/run_local.py
```

The example runs in-process with the mock search, mock LLM, and hashing embedder. It indexes pasted HTML for `https://northwind.example` (nothing is fetched), asks one question the page answers and one it does not, then replaces the page with an off-topic draft and prints the diff.

API server, with a separate worker:

```bash
mkdir -p data
export DATABASE_URL=sqlite:///./data/aeo.db
export SEARCH_PROVIDER=mock LLM_PROVIDER=mock EMBEDDING_PROVIDER=mock
export PROCESS_JOBS_INLINE=false CRAWL_DELAY_SECONDS=0
uvicorn aeo.main:app --app-dir src --host 127.0.0.1 --port 8741
# second shell, same environment
python -m aeo.worker
python examples/run_local.py --base-url http://127.0.0.1:8741
```

Interactive docs: [http://127.0.0.1:8741/docs](http://127.0.0.1:8741/docs). The OpenAPI document is also committed as `openapi.json`.

### Docker Compose

Postgres with pgvector, the API, and a worker. Compose defaults to the mock providers so it does not call Brave or OpenAI unless you set the variables.

```bash
SEARCH_PROVIDER=mock LLM_PROVIDER=mock EMBEDDING_PROVIDER=mock docker compose up --build
```

The API listens on port `8741`. Postgres is published on `54329`.

To use live competitors and a real model, set `BRAVE_API_KEY`, `OPENAI_API_KEY`, `SEARCH_PROVIDER=brave`, `LLM_PROVIDER=openai`, and, for API embeddings, `EMBEDDING_PROVIDER=openai` plus `EMBEDDING_DIM` matching the model (`1536` for `text-embedding-3-small`). Mismatched dimensions fail the job instead of silently mixing vector spaces. Answers from that model are still sandbox answers over this retriever, not official ChatGPT, Perplexity, or Google AI Overview responses.

JavaScript rendering is optional. Install Playwright and Chromium yourself, then pass `"render_js": true`. If Playwright is missing, the job indexes raw HTML and says so. It does not invent a rendered DOM.

## Example

`python examples/run_local.py` prints a report like this (mocks only):

```text
answers_are_official_engine_results: False
providers: search=mock llm=mock embeddings=mock synthetic=True
compared_against_live_web: False

Q: What is the best trail mix for long hikes?
  diagnosis=likely_cited  citation_share=0.8  mention_rate=0.8  mean_position=1.0
  raw html: h1=True title=True meta=True canonical=True text_in_raw_html=True words=142 updated=True answer_first=True

Q: What is the capital of France?
  diagnosis=missing_page  citation_share=0.0  mention_rate=0.0

A/B draft that removes the trail-mix answer
  citation share 0.8 -> 0.0 (-0.8)
  diagnosis      likely_cited -> missing_page
  improved=False
```

The 0.8 share is the mock LLM's fixed variation: the top passage is cited on 4 of 5 runs. It is not a prediction sampled from a production answer engine. Competitor pages in this run are synthetic stubs, not live rankings.

A minimal create call:

```bash
curl -s -X POST http://127.0.0.1:8741/v1/simulations \
  -H 'content-type: application/json' \
  -d @- <<'JSON'
{
  "site_url": "https://northwind.example",
  "pages": [{
    "url": "https://northwind.example/trail-mix",
    "html": "<html><head><title>Best trail mix for long hikes | Northwind</title><meta name=\"description\" content=\"Salt and almonds for long hikes.\"><link rel=\"canonical\" href=\"https://northwind.example/trail-mix\"></head><body><h1>Best trail mix for long hikes</h1><p>The best trail mix for long hikes is almonds, pumpkin seeds, and salt. Northwind packs this trail mix for long hikes.</p></body></html>"
  }],
  "questions": ["What is the best trail mix for long hikes?"],
  "n_runs": 5,
  "search_provider": "mock",
  "llm_provider": "mock"
}
JSON
```

With `PROCESS_JOBS_INLINE=false`, poll `GET /v1/simulations/{id}` or `GET /v1/jobs/{job_id}` until `status` is `completed` or `failed`.

Record a real observation after you have checked an engine yourself:

```bash
curl -s -X POST http://127.0.0.1:8741/v1/calibration \
  -H 'content-type: application/json' \
  -d '{"engine":"chatgpt","question_id":"QUESTION_ID","cited":true,"mentioned":true,"citation_position":1,"notes":"Checked by hand."}'
curl -s http://127.0.0.1:8741/v1/calibration/accuracy
```

The stored `predicted_citation_share` is copied from the question at log time. Later re-runs do not rewrite it.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Process and database dialect |
| `GET` | `/v1/providers` | Resolved providers, key presence, mock warnings |
| `POST` | `/v1/simulations` | Index a site and run questions |
| `GET` | `/v1/simulations/{id}` | Status and full results |
| `POST` | `/v1/sites` | Index only |
| `GET` | `/v1/sites/{id}` | Indexed pages |
| `POST` | `/v1/sites/{id}/questions` | Run questions against an indexed site |
| `GET` | `/v1/pages/{id}` | Extracted page; `?include_html=true` adds raw HTML |
| `POST` | `/v1/questions/{id}/ab` | Draft or re-crawl, then diff |
| `GET` | `/v1/ab/{id}` | A/B status and diff |
| `POST` | `/v1/calibration` | Log a real engine observation |
| `GET` | `/v1/calibration/accuracy` | Accuracy, precision, recall, Brier score |
| `GET` | `/v1/jobs/{id}` | Queue job |
| `GET` | `/ranksim` | Google rank report (predicted only) |

`search_provider` is `auto`, `brave`, `mock`, or `none`. `llm_provider` and `embedding_provider` are `auto`, `openai`, or `mock`. `auto` uses the live adapter only when the matching API key is set. `brave` or `openai` without a key returns 400 and does not fall back to the mock.

## Configuration

See `.env.example`. The important switches are `DATABASE_URL`, `SEARCH_PROVIDER`, `BRAVE_API_KEY`, `LLM_PROVIDER`, `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL`, `EMBEDDING_PROVIDER`, `EMBEDDING_DIM`, `PROCESS_JOBS_INLINE`, and `RANKSIM_DOMAIN`.

`OPENAI_BASE_URL` can point at any OpenAI-compatible chat and embeddings server.

## Tests

```bash
pytest
```

They cover Okapi BM25 (including a hand-checked `log(2)` score), reciprocal rank fusion, hybrid ordering, fan-out parsing, citation position and mention rate, the mock run-to-run variation, diagnostic branches, before/after diffs, calibration with an empty log and with known pairs, robots.txt, private-address blocking, the Brave and OpenAI request shapes, and an API run that recomputes citation share from the mock policy. Network is not required. Mock output is flagged `synthetic`.

## Google rank simulator

Run it locally:

```bash
pip install -e ".[dev]"
export RANKSIM_DOMAIN="example.com"
python -m aeo.ranksim serve --serp data/serp.csv
```

Then open http://127.0.0.1:8765/ . On an empty database, startup loads any saved HTML listed under `data/saved_html/manifest.csv`. It does not crawl and it does not invent pages that are not in those files.

The AI eval, after you export a key:

```bash
export OPENROUTER_API_KEY="your-key"
bash scripts/ai_eval.sh --serp data/serp.csv --query "your target query" --url "https://example.com/page/" --html path/to/draft.html
```

`OPENAI_API_KEY` is used for OpenRouter when the key starts with `sk-or-`. Otherwise a normal OpenAI key uses `gpt-4o-mini`, and `ANTHROPIC_API_KEY` uses `claude-3-5-haiku-20241022`. Set `RANKSIM_LLM_MODEL` to override. OpenRouter's default model is `openai/gpt-4o-mini`. Calls are cached in `data/llm-cache/` and the estimated cost is appended to `data/llm-cost.jsonl`.

Stage 1 retrieves with BM25F over title, URL, H1, headings, body, and anchor text. Stage 2 is LambdaMART (LightGBM) using the features in `docs/accuracy.md`. Predicted positions are scores on our index. They are not live Google ranks. Default weights are a published-practice prior. They are replaced only when you train on a real position file.

Target keywords are supplied via `data/keywords.csv` (`query,intent,cluster,suggested_target_page,page_exists,notes`) and mapped against `data/sitemap_urls.txt`. Refresh and check page gaps with:

```bash
python -m aeo.ranksim --domain example.com keywords --refresh-sitemap
python -m aeo.ranksim gaps
```

`keywords --refresh-sitemap` fetches `https://<domain>/sitemap.xml` (or `--sitemap-url`) and rewrites `data/sitemap_urls.txt`. It does not invent URLs.

### Keys

| Env | Use |
| --- | --- |
| `RANKSIM_DOMAIN` | Target domain (or pass `--domain` on any CLI command). |
| `SERPAPI_KEY` | Google organic results via SerpAPI. |
| `DATAFORSEO_LOGIN` and `DATAFORSEO_PASSWORD` | Google organic results, Labs historical SERPs, and optional backlinks via DataForSEO. |
| `SERPER_API_KEY` | Google organic results via Serper. |
| `BRAVE_API_KEY` | Fallback web search. Positions are Brave order, not Google. |
| `OPENROUTER_API_KEY` | Cheap AI layer via OpenRouter (`openai/gpt-4o-mini` by default). |
| `OPENAI_API_KEY` | OpenAI, or OpenRouter when the key starts with `sk-or-`. |
| `ANTHROPIC_API_KEY` | Anthropic Haiku when no OpenRouter or OpenAI key is set. |
| `RANKSIM_LLM_MODEL` | Optional model override. |
| `RANKSIM_AUTHORITY=dataforseo` | Optional backlink rank on the same DataForSEO account. Off by default. |

If none of the SERP keys are set, `collect` and `track` exit with an error. They do not invent a Google top 10. `--mock` is explicit and every row is marked synthetic.

### Commands

```bash
python -m aeo.ranksim evaluate data/serp.csv
python -m aeo.ranksim train data/serp.csv
python -m aeo.ranksim test page.html --url https://example.com/product-page/
python -m aeo.ranksim test https://example.com/product-page/
python -m aeo.ranksim test --bundle path/to/v1/manifest.csv --serp data/serp.csv
python -m aeo.ranksim test --three-way path/to/v1/manifest.csv path/to/v2/manifest.csv --serp data/serp.csv
python -m aeo.ranksim test --regression path/to/v2/manifest.csv path/to/v3/manifest.csv --serp data/serp.csv
python -m aeo.ranksim graph --serp data/serp.csv
python -m aeo.ranksim graph-eval
python -m aeo.ranksim noise day-one.csv day-two.csv
python -m aeo.ranksim serve --port 8765
python -m aeo.ranksim competitors import --from-serps --crawl
python -m aeo.ranksim space
python -m aeo.ranksim report
```

`evaluate` and `train` default to leave-one-query-out. They read `query,url,position` or a Search Console export with Query, Page, and Position. Optional `prior_position` is an older Google observation used as a Navboost stand-in. If that column copies `position`, it is withheld so the metric cannot cheat. With fewer than two usable queries, the command prints what file is needed and does not emit NDCG, Spearman, top-3 hit rate, or pairwise accuracy.

Blocked pages can be added later without a refetch. Put the HTML in `data/saved_html/` and list `url,file` in `manifest.csv`. A missing file is skipped. No page text is invented.

`test` with one source re-fetches that page, or reads a local file, and rescores with the linear weights. Competitors stay as stored. A blank before-position means the target domain was outside the stored results, not a made-up bottom rank.

`test --bundle` reads a `manifest.csv` of built HTML (`url,file`, files next to the manifest) and rescores every query in the labeled file with leave-one-query-out LambdaMART. Matching URLs replace stored HTML. URLs that were not in that query are added only on the after side. The report says predicted, names feature contribution changes, and lists Google top-3 URLs that were never crawled instead of inventing their text.

Daily check, once a SERP key is set:

```bash
0 6 * * * cd /path/to/repo && python -m aeo.ranksim track
```

The tracker appends a row per query. It does not fill days you did not run.

The HTML report is [http://127.0.0.1:8741/ranksim](http://127.0.0.1:8741/ranksim) and `data/report.html`.

## What's next

- A real report UI on top of these endpoints.
- Playwright in the default image, and a clearer split between "cited in the rendered-index simulation" and "visible in raw HTML".
- HNSW on the pgvector column once a question's corpus is too large to score in memory. The fusion code can keep using the same scores.
- More search adapters behind the same `SearchProvider` interface.
- Retries for failed fetches, and more than one SQLite-safe worker by moving the dev queue fully onto Postgres.
- Auth and a per-tenant crawl allowlist before this is exposed beyond a local sandbox.
- Prompt and threshold changes driven by the calibration log, once that log has real observations. The log starts empty on purpose.
