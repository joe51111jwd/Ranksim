# Grok Bot Autonomous Execution Playbook: `Ranksim` Category Web & Anti-Rot Edit-Outcome Engine

> **Target Repository:** `joe51111jwd/Ranksim`  
> **Runtime Platform:** **Grok Bot** (persistent cloud computer with terminal, filesystem, browser, GitHub integration, and repeatable scheduled workflows).  
> **Total 12-Month Budget Cap:** **`$300` USD** (hard-capped; Phase 0 & Phase 1 cost **`$0`**).  
> **Primary Goals:**
> 1. Build and **visually expose** the complete **Category Web** (`/web`) — all pages, sitemaps, internal links, cross-domain links, web-wide authority, semantic neighborhoods, and SERP competition edges connected in one inspectable graph.
> 2. Mine **real edit-to-rank causal data FAST** (days, not months) using a **two-track anti-rot architecture**:
>    - **Track A (Fast Historical Bootstrap):** DataForSEO Labs Historical SERPs (`$0.00012`/monthly SERP) + free Wayback Machine CDX (`collapse=digest`, raw `id_` fetches) + Common Crawl monthly archives + optional free Google Search Console.
>    - **Track B (Live Rolling Engine):** Automated biweekly DataForSEO Standard Queue sweeps (`$0.60`/1,000 SERPs) + atomic same-day HTML fetches + `content_sha256` edit diffing + exponential recency decay.
> 3. Push `Ranksim` held-out leave-one-query-out **pairwise accuracy past `0.70`**, and validate **directional edit-outcome accuracy** on real observed competitor & first-party edits.

---

## 0. Grok Bot Setup, Roles & Hard Guardrails

### 0.1 Recommended Grok Bot Configuration
Grok Bot runs on one shared persistent cloud computer per user account and performs best with **narrow roles**, **explicit workflows**, and **clear approval gates**. You may run this playbook either sequentially with one orchestrator bot or split across **four dedicated named bots** sharing `/workspace/Ranksim`:

| Bot Name | Narrow Role | Phases Owned | Cadence |
| --- | --- | --- | --- |
| `ranksim-web-builder` | Schema, HTML hygiene, Common Crawl Web Graph, Category Web crawler, and interactive `/web` UI | Phases 0 & 1 | One-time build + monthly graph refresh |
| `ranksim-edit-miner` | Multi-niche keyword panel, DataForSEO Historical SERPs, Wayback/CC historical HTML diffs, edit feature extraction, GSC import | Phase 2 | Fast bootstrap (2–5 days), re-run per new niche |
| `ranksim-live-tracker` | Biweekly atomic `ranksim sweep` (DataForSEO Standard Queue + same-day HTML + sitemap diffs + hash-cached DeepSeek judge) | Phase 3 | Scheduled every 14 days (+ Day 1 & Day 7 initial calibration) |
| `ranksim-model-eval` | LambdaMART recency/consensus training, feature ablations, edit-delta model, regression tests, PRs & reports | Phase 4 | After every phase & every biweekly sweep |

### 0.2 Hard Safety, Cost & Truthfulness Guardrails (NEVER VIOLATE)
1. **Mandatory Spend Approval Gates:**
   - **Never** send paid API requests until you run `--dry-run`, print the exact request count and estimated USD cost, and confirm it is under `MAX_RUN_USD`.
   - **Pause and ask the user for approval** before any single command estimated to cost **`> $20`**, before cumulative spend crosses **`$100` / `$200` / `$300`**, and before pushing to `main` (prefer feature branches + PRs unless the user explicitly approves direct pushes).
2. **Never Fabricate Data (Matches Existing `Ranksim` Policy):**
   - Never invent HTML, scores, rankings, or backlink values for missing/blocked URLs.
   - Missing HTML stays `uncovered` or `quarantined`; missing authority stays `None` (LightGBM `NaN`).
   - Always label simulator outputs `PREDICTED` (never claim they are live Google ranks).
3. **Polite & Legal Crawling Only:**
   - Respect `robots.txt` on every direct HTTP crawl. Never bypass CAPTCHAs, WAFs, login walls, or anti-bot challenges.
   - Wayback Machine CDX API: **max 20 requests/minute** (`>= 3.0s` spacing or token bucket), descriptive `User-Agent`, and **ALWAYS** fetch raw archived HTML via `/web/{timestamp}id_/{url}` (the `id_` suffix is mandatory so Wayback does not inject its toolbar JS/HTML).
   - Direct competitor crawling: max `1–2 req/sec` per host; parallelize **across** different hosts, never hammer a single domain.
4. **Zero Secret Leaks:**
   - Read credentials strictly from environment variables / `.env` (already gitignored). Never log, print, or commit API keys.
5. **Anti-Rot Temporal Invariants:**
   - Every live SERP snapshot MUST have its top-10 HTML fetched the **same UTC day** under a shared `snapshot_id`.
   - Every historical edit event MUST satisfy strict causality: `html_before_ts <= serp_t1_date < html_after_ts <= serp_t2_date`. Never leak future HTML into a past SERP label.

### 0.3 Workspace Bootstrap (Run Once First)
```bash
git clone https://github.com/joe51111jwd/Ranksim.git /workspace/Ranksim
cd /workspace/Ranksim
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pip install trafilatura duckdb httpx[http2] simhash
pytest
```

Required environment variables (keep in local `.env`, never commit):
```bash
# Paid APIs (only needed starting Phase 2 / Phase 3)
DATAFORSEO_LOGIN=""
DATAFORSEO_PASSWORD=""
OPENROUTER_API_KEY=""
RANKSIM_LLM_MODEL="deepseek/deepseek-chat"   # cheap, strong structured scorer/classifier
RANKSIM_AUTHORITY="dataforseo"

# Hard spend limits enforced in code
RANKSIM_MAX_RUN_USD="20.0"
RANKSIM_TOTAL_BUDGET_USD="300.0"

# Optional storage (for scaling past local disk)
RANKSIM_R2_BUCKET=""
RANKSIM_R2_ENDPOINT=""
RANKSIM_R2_ACCESS_KEY_ID=""
RANKSIM_R2_SECRET_ACCESS_KEY=""

# Optional free first-party Google Search Console
GSC_CREDENTIALS_JSON=""
GSC_SITE_URL="sc-domain:smartcrewhq.com"
```

---

## 1. Phase 0 — Zero-Cost Anti-Rot Foundation (`$0`, Day 1)

**Objective:** Fix the core schema limitations in `Ranksim` (versioned HTML so edits are never overwritten), add clean HTML hygiene/quarantine, wire the free **Common Crawl Monthly Web Graph** (145.6M domains, PageRank + Harmonic Centrality), and verify baseline tests + held-out accuracy.

### Task 0.1 — Upgrade Storage Schema (`src/aeo/ranksim/store.py`)
Currently `RsPage` uses `url` as its sole primary key, overwriting old HTML on every recrawl. Keep existing tables backward-compatible so current tests pass, and add five new anti-rot tables:

1. **`rs_snapshots`**
   - `snapshot_id` (String PK, e.g., `2026-12-05T00Z-panel-v1`)
   - `kind` (`live_sweep`, `historical_backfill`, `gsc_import`)
   - `provider` (`dataforseo_standard`, `dataforseo_historical`, `gsc`, `manual`)
   - `location_code` (Integer, default `2840` = US), `device` (`desktop`), `language_code` (`en`)
   - `captured_at` (DateTime UTC), `notes` (Text)
2. **`rs_serp_snapshots`**
   - `id` (PK), `snapshot_id` (FK -> `rs_snapshots`), `query` (indexed), `position` (Integer), `url` (normalized), `domain`, `title`, `snippet`, `serp_features_json` (JSON: `ai_overview`, `paa`, `video`, `local_pack`, `forum_pack`), `observed_date` (String `YYYY-MM-DD`, indexed)
3. **`rs_page_versions`** (immutable append-only HTML/text versions — **never overwrite!**)
   - `id` (PK), `url` (indexed), `canonical_url`, `domain` (indexed), `snapshot_id` (nullable FK)
   - `captured_at` (DateTime UTC, indexed), `http_status` (Integer)
   - `html_source` (`live_crawl`, `wayback_id`, `common_crawl`, `saved_html`)
   - `html_age_days` (Float — `0.0` for same-day live fetches)
   - `quarantine_status` (`clean`, `soft_404`, `bot_block`, `js_shell`, `login_wall`, `thin`, `error`)
   - `raw_html_zstd` (LargeBinary or external R2 key `storage_uri`)
   - `raw_html_sha256` (String 64), `main_text_sha256` (String 64, indexed), `simhash64` (String 16)
   - `title`, `h1`, `headings_text`, `main_text` (boilerplate-stripped), `word_count`, `table_count`, `has_faq`, `schema_types_json`, `internal_link_count`, `external_link_count`, `etag`, `last_modified`
4. **`rs_edit_events`** (first-class causal training records)
   - `id` (PK), `url` (indexed), `domain` (indexed), `query` (indexed)
   - `source` (`historical_wayback`, `historical_cc`, `live_sweep`, `gsc_git`)
   - `before_version_id` (FK -> `rs_page_versions`), `after_version_id` (FK -> `rs_page_versions`)
   - `t1_date`, `edit_detected_date`, `t2_date`, `t3_28d_date` (nullable)
   - `rank_before` (Float), `rank_after` (Float), `rank_after_28d` (Float, nullable)
   - `rank_delta` (Float; **positive = improved**, i.e., `rank_before - rank_after`)
   - `domain_median_delta` (Float — confounder control), `in_core_update_window` (Boolean)
   - `is_control` (Boolean — `True` for matched flat non-movers)
   - `diff_features_json` (JSON of structured deterministic + LLM edit features)
   - `edit_category` (String: `content_expansion`, `title_h1_retargeting`, `table_faq_schema`, `freshness_refresh`, `internal_linking`, `pruning`, `template_redesign`, `cosmetic_noise`, `no_edit`)
5. **`rs_web_edges`** & **`rs_domain_graph`**
   - `rs_web_edges`: `id`, `snapshot_id`, `source_url`, `target_url`, `source_domain`, `target_domain`, `edge_type` (`internal_body`, `internal_nav`, `cross_domain`, `serp_rank`, `semantic_knn`), `anchor_text`, `weight` (Float)
   - `rs_domain_graph`: `domain` (PK), `archetype` (`vendor`, `directory`, `forum`, `editorial`, `unknown`), `cc_release` (e.g., `cc-main-2026-sep-oct-nov`), `cc_pagerank` (Float), `cc_pagerank_rank` (Integer), `cc_harmonic_centrality` (Float), `cc_hc_rank` (Integer), `dfs_backlink_rank` (Float, nullable), `dfs_referring_domains` (Integer, nullable), `dfs_updated_at` (DateTime, nullable)

### Task 0.2 — Build HTML Hygiene & Quarantine Pipeline (`src/aeo/ranksim/hygiene.py`)
Implement `clean_and_classify_html(url: str, html: str, http_status: int)` that:
1. **Detects & quarantines garbage fetches** before they can poison features:
   - `bot_block`: matches Cloudflare ("Just a moment", "cf-browser-verification", "Attention Required"), Akamai/PerimeterX/DataDome/Imperva/CAPTCHA markers, or `http_status in {403, 429, 503}`.
   - `soft_404`: HTTP 200 but title/H1 contains "404", "Page Not Found", "Nothing Found", "Oops! That page can't be found" and clean body `< 150` words.
   - `js_shell`: `<div id="root"></div>` / `<div id="__next"></div>` / "Enable JavaScript to run this app" with clean body `< 60` words.
   - `login_wall`: "Sign in to continue", "Create an account to view", paywall gates with body `< 120` words.
2. **Separates main content from site chrome:**
   - Use `trafilatura.extract(html, include_tables=True, include_comments=False, favor_precision=True)` for `main_text` (falling back to existing `extract_html` only when `trafilatura` returns empty on clean short pages).
   - Keep **full raw BeautifulSoup DOM parsing** for extracting `<a href>` links so the Category Web captures both navigation (`nav`/`header`/`footer` -> `internal_nav`) and editorial in-body links (`main`/`article` -> `internal_body`).
3. **Canonicalizes URLs & hashes cleanly:**
   - Strip tracking params (`utm_*`, `fbclid`, `gclid`, `ref`, `mc_*`), fragments, and redundant trailing-slash variants; record `<link rel="canonical">`.
   - Compute `main_text_sha256` on normalized whitespace-collapsed `main_text` (ignoring volatile timestamps/CSRF tokens so cosmetic HTML noise doesn't trigger fake edit events!).
   - Compute 64-bit `simhash64` for near-duplicate detection (`hamming_distance <= 3`).

### Task 0.3 — Wire Free Common Crawl Monthly Web Graph (`src/aeo/ranksim/cc_graph.py`)
Common Crawl publishes a free monthly Domain-Level Web Graph (**145.6M domains, 1.7B links**) with precomputed PageRank and Harmonic Centrality:
- Latest release URL pattern:
  `https://data.commoncrawl.org/projects/hyperlinkgraph/cc-main-2026-sep-oct-nov/domain/cc-main-2026-sep-oct-nov-domain-ranks.txt.gz`
  *(Check `https://commoncrawl.github.io/cc-webgraph-statistics/` or `graphinfo.json` for the newest release ID automatically!)*
- Format note: domains in Common Crawl rank files are stored in **reverse domain notation** (e.g., `com.smartcrewhq`, `com.hcss`, `com.g2`). Flip them back (`".".join(reversed(rev_host.split(".")))`).
- **Stream-filter without blowing disk:** Stream the `.txt.gz` directly with `httpx` + `gzip` (or load via DuckDB) and either:
  - Keep top 2M domains + all domains seen in our corpus/competitors in a compact local SQLite/DuckDB index (~150 MB), OR
  - Filter on the fly for our target domain list (`smartcrew/competitors.csv` + all SERP domains) in `< 90 seconds`!
- Add CLI command: `python -m aeo.ranksim cc-graph --release latest --sync`
- Add two monotone-increasing features in `src/aeo/ranksim/features.py`:
  - `cc_log_pagerank` (`log10(cc_pagerank + 1e-12)`, `None` if domain absent)
  - `cc_log_hc` (`-log10(cc_hc_rank)` or normalized harmonic centrality, `None` if domain absent)

### Phase 0 Acceptance Check
```bash
pytest
python -m aeo.ranksim cc-graph --release latest --sync
python -m aeo.ranksim evaluate smartcrew/serp.csv
```
- All existing tests pass + new unit tests for `hygiene.py`, `cc_graph.py`, and versioned `store.py` pass.
- Print the exact before/after leave-one-query-out pairwise accuracy on `smartcrew/serp.csv` with `cc_log_pagerank` + `cc_log_hc` added.

---

## 2. Phase 1 — Build & Visually Expose the Category Web (`$0`, Days 1–3)

**Objective:** Build the full interconnected **Category Web** across SmartCrew and its category competitors, wire Category Web features into the ranker, and build an **interactive `/web` visualization** so anyone can see how every page, site, link, and query in the category connects.

### Task 1.1 — Full-Category Sitemap & Link Web Crawler (`src/aeo/ranksim/category_web.py`)
Replace the tiny 60-fetch cap in `linkgraph.py` with a proper, polite, async Category Web crawler:
1. **Seed discovery per domain:**
   - Read target domains from `smartcrew/competitors.csv` + all domains appearing in `rs_serp_snapshots` + `smartcrewhq.com`.
   - Classify each domain's `archetype`:
     - `directory`: `g2.com`, `capterra.com`, `softwareadvice.com`, `getapp.*`, `trustradius.com`, `crowdreviews.com`, `sourceforge.net`, `slashdot.org`, `itqlick.com`, `startupstash.com`, `softwr.com`
     - `forum`: `reddit.com`, `facebook.com`, `quora.com`, `linkedin.com`, `youtube.com`
     - `editorial`: known publications/blogs (or detected via URL/schema heuristics)
     - `vendor`: direct SaaS/category competitors (default for product sites)
2. **Smart per-host budgets (fast + balanced):**
   - `smartcrewhq.com` (our site): fetch **100%** of `sitemap.xml` (nested sitemap indexes supported) + BFS up to depth 4 (cap 2,000 pages).
   - `vendor` competitors: fetch `sitemap.xml` + BFS prioritized by shallow depth & category URL patterns (`/compare/`, `/alternative`, `/features/`, `/solutions/`, `/pricing/`, `/blog/`, `/industries/`), cap **500 pages/host** initially (configurable up to `2,000`).
   - `directory` & `forum` domains: **DO NOT crawl full sitemaps.** Fetch ONLY the specific URLs appearing in tracked SERPs + 1-hop related category pages (cap **100 pages/host**).
3. **Polite async execution:**
   - Use `asyncio` + `httpx.AsyncClient(http2=True)` with `asyncio.Semaphore(25)` globally and **per-host lock + `1.0s` delay** (respecting `robots.txt` `Crawl-delay`).
   - Send `If-None-Match` / `If-Modified-Since` headers on recrawls so unchanged pages return `304 Not Modified` instantly.
   - Store every clean page in `rs_page_versions` (compressed with `zstd`) and every link in `rs_web_edges` (`internal_body`, `internal_nav`, `cross_domain`).
4. **Compute the 4th Edge Layer (Semantic Similarity) & Category Metrics:**
   - Embed every clean page's `title + h1 + headings + top 400 words` (using a fast local embedding model like `sentence-transformers/all-MiniLM-L6-v2` or `BAAI/bge-small-en-v1.5` running locally on CPU for `$0` — way better than the current hashing embedder!).
   - Build top-5 cosine similarity edges (`semantic_knn`, threshold `>= 0.55`) across pages in the category.
   - Compute real **Category Web features** for `features.py`:
     - `cat_internal_pagerank`: PageRank on the domain's full internal link graph (weighting `internal_body` links 3× higher than `internal_nav` boilerplate links).
     - `cat_cross_domain_inlinks`: count of distinct category domains linking to this URL/domain.
     - `cat_anchor_bm25`: BM25 over all real body anchor texts pointing to the URL.
     - `site_focus` & `site_radius`: computed over real local dense embeddings of the domain's full sitemap (no longer hashing stubs!).
     - `category_cluster_coverage`: fraction of semantic topic clusters in the category where this domain has at least one clean page.
     - `link_depth`, `orphan` (zero `internal_body` inlinks excluding homepage), `cannibalization_score` (max cosine similarity to another page on the *same* domain targeting the same query).
- Add CLI command: `python -m aeo.ranksim web-crawl --competitors smartcrew/competitors.csv --vendor-cap 500 --directory-cap 100`

### Task 1.2 — Interactive Category Web Visualization (`/web` & `/api/web.json`)
Add two endpoints to `src/aeo/ranksim/serve.py` and render templates in `src/aeo/ranksim/web_ui.py`:
1. **`GET /api/web.json`**: Returns structured JSON containing:
   - `nodes`: `{id, url, domain, archetype, title, word_count, pagerank, cc_pagerank, depth, orphan, real_best_rank, predicted_best_rank, queries, edit_count, last_rank_delta, cluster_id, x, y}` (precompute clean deterministic force/UMAP layout coordinates in Python or let Canvas/Sigma.js lay them out cleanly so 5,000+ nodes render at 60fps!).
   - `edges`: `{source, target, edge_type, anchor, weight}`
   - `domains`: domain summary stats (pages crawled, avg depth, orphan count, SERP share of voice, CC PageRank, category cluster coverage).
   - `gaps`: topic clusters where >= 3 competitors have interlinked pages and `smartcrewhq.com` has 0 pages.
2. **`GET /web`**: A rich, standalone interactive HTML page (using Cytoscape.js or Sigma.js / D3 Canvas loaded cleanly, zero build step required) with:
   - **Visual Web Canvas:**
     - Color nodes by domain (Client = bright emerald/cyan, Direct Vendors = distinct warm palette, Directories = muted slate, Queries = diamond hub nodes).
     - Size nodes by combined authority / SERP top-10 appearances.
     - Ring indicator for **orphan pages** (red dashed ring) and **recent rank movers** (green halo = climbed `>= 3`, red halo = dropped `>= 3`).
   - **Control Bar:**
     - Filter by Domain(s) / Archetype (`vendor`, `directory`, `forum`, `ours`).
     - Toggle Edge Layers independently: `Internal Body Links`, `Internal Nav Links`, `Cross-Domain Links`, `SERP Query Edges`, `Semantic Topic Edges`.
     - Highlight modes: `Authority / PageRank`, `Orphan & Depth Issues`, `Category Gaps`, `Winning vs Losing Edits`.
     - Search box (jump to any URL, domain, or query).
   - **Inspector Drawer (Click Any Node):**
     - Live vs. Predicted ranks across all queries it appears on.
     - Incoming & outgoing links + exact anchor texts.
     - Historical Edit Timeline (once Phase 2 runs: show before/after diff summary + how Google rank moved!).
     - One-click **"Simulate Adding Internal Link From This Page"** or **"Open in Pre-Publish Checker (`/check`)"**.
3. Add a prominent top-nav link `<a href="/web">Category Web</a>` on `/` and `/space` in `src/aeo/ranksim/demo.py`.

### Phase 1 Acceptance Check (Use Grok Bot's Built-In Browser!)
```bash
python -m aeo.ranksim web-crawl --competitors smartcrew/competitors.csv --vendor-cap 300 --directory-cap 50
python -m aeo.ranksim serve --port 8765
```
- Open `http://127.0.0.1:8765/web` in Grok Bot's browser.
- Verify `/api/web.json` returns `> 500` clean page nodes and `> 2,000` real edges across SmartCrew + competitors, zero JS console errors, working layer toggles, and working node inspector drawer.
- Capture a screenshot of `/web` and include stats (domains crawled, clean pages, quarantined pages, internal/cross-domain edges, orphan count) in your status report.

---

## 3. Phase 2 — Fast Historical Edit-Outcome Miner (`$25–$50` Cap, Days 3–6)

**Objective:** Acquire **500–2,000 real, verified `(before_html, after_html, edit_diff -> rank_delta)` causal training pairs THIS WEEK** — without waiting 6 months and without wasting money on static SERP dumps.

### Task 2.1 — Build a Multi-Niche Keyword Panel (`data/panel_keywords.csv`)
To avoid overfitting to 16 construction queries (and to mine enough real edits fast), build a **600–1,000 query panel** across **4 B2B SaaS verticals**:
1. **Construction / Civil / Dirtworks Software (~250 queries):** Seed from `smartcrew/keywords.csv` (150 queries) + expand with comparison/alternative/category/pricing queries (`hcss heavyjob alternative`, `construction field management software`, `civil estimating software`, `heavy equipment tracking software`, etc.).
2. **Field Service Management SaaS (~200 queries):** e.g., `servicetitan alternative`, `hvac scheduling software`, `jobber vs housecall pro`, etc.
3. **Construction Project Management / Estimating (~200 queries):** e.g., `procore alternative`, `buildertrend pricing`, `contractor estimating software`, etc.
4. **Fleet / Logistics / Asset Tracking SaaS (~150 queries):** e.g., `samsara alternative`, `fleet maintenance software`, `gps asset tracking for heavy equipment`, etc.

*Why 4 adjacent B2B SaaS verticals?* They share Google's B2B commercial SERP dynamics (SaaS vendors vs. G2/Capterra/Reddit/editorial listicles), while giving **domain-disjoint niches** so we can strictly test whether a model trained on Niches 2–4 predicts Google rankings and edit outcomes accurately on Niche 1 (SmartCrew)!

### Task 2.2 — DataForSEO Labs Historical SERP Puller (`src/aeo/ranksim/historical_serp.py`)
Implement a cached client for DataForSEO Labs Historical SERPs:
- **Endpoint:** `POST https://api.dataforseo.com/v3/dataforseo_labs/google/historical_serps/live`
- **Pricing:** **`$0.00012` per monthly SERP snapshot** (approx. `$0.12` per 1,000 monthly SERPs; 800 queries × 12 months = 9,600 monthly SERPs ≈ **`$1.20–$5.00`** total!).
- **Request payload per keyword:**
  ```json
  [{
    "keyword": "hcss heavyjob alternative",
    "location_code": 2840,
    "language_code": "en",
    "date_from": "2025-11-01",
    "date_to": "2026-11-30"
  }]
  ```
- **Concurrency:** Max 20 concurrent requests (DataForSEO allows up to 30 simultaneous).
- **Mandatory Dry-Run & Disk Cache:**
  - Cache every raw JSON response to `data/cache/dfs_historical/{sha256(payload)}.json` so re-runs cost `$0`.
  - Implement `--dry-run` that prints total keyword count, expected monthly snapshots, and worst-case USD cost before executing.
  - **Pause for user approval if estimated cost `> $20`.**
- Parse every monthly SERP (`organic` items positions 1–20 + SERP features) into `rs_snapshots` and `rs_serp_snapshots`.

### Task 2.3 — Rank Mover & Matched Control Detector (`src/aeo/ranksim/edit_miner.py`)
Scan consecutive monthly SERP snapshots `(M, M+1)` across all queries in `rs_serp_snapshots`:
1. **Identify Movers:**
   - **Climbers:** URL ranked in `[4..20]` (or absent/21) in month `M`, moved up by `rank_before - rank_after >= 3` in month `M+1` (or entered Top 10 from outside Top 10).
   - **Droppers:** URL ranked in `[1..15]` in month `M`, dropped by `>= 3` positions in month `M+1` (or exited Top 10).
2. **Sample Matched Flat Controls (CRITICAL for avoiding bias!):**
   - For every mover `(query, M -> M+1)`, sample **1 control URL** on the exact same `(query, M -> M+1)` whose rank moved by `|delta| <= 1`.
   - *Why?* If you only fetch HTML for movers, the model can't tell whether an edit *caused* a move or whether competitors edit pages constantly without moving! Controls teach the model which edits are **ineffective**.
3. **Compute Confounder Flags (CRITICAL for causal validity!):**
   - `domain_median_delta`: median rank delta of *all other URLs on the same domain* across all tracked queries in `M -> M+1`. If a whole domain jumped +6 across 20 queries, that's likely a domain/core-update effect, not a single page edit!
   - `in_core_update_window`: boolean lookup table of confirmed Google Core Update / Spam Update date ranges (maintained in `data/google_updates.json`).
   - Prioritize mining URLs where `|rank_delta - domain_median_delta| >= 2.5` (page-specific movement!).

### Task 2.4 — Free Historical HTML Diff Fetcher (`src/aeo/ranksim/archive_diff.py`)
For ONLY the prioritized Mover + Control `(url, M, M+1)` candidates (~1,000–3,000 unique URLs, NOT the whole internet!):

1. **Query Wayback Machine CDX Index FIRST (FREE):**
   ```text
   GET https://web.archive.org/cdx/search/cdx
     ?url={url}
     &output=json
     &fl=timestamp,original,statuscode,mimetype,digest,length
     &filter=statuscode:200
     &filter=mimetype:text/html
     &collapse=digest
     &from={M_minus_60_days_YYYYMMDD}
     &to={M_plus_1_end_YYYYMMDD}
   ```
   - **Rate limit strictly to `<= 20 req/min`** (`sleep >= 3.0s`, exponential backoff on `429`/`503`, descriptive `User-Agent: RanksimResearchBot/1.0 (+https://github.com/joe51111jwd/Ranksim)`).
   - Because `collapse=digest` drops identical snapshots, you instantly see **whether the page actually changed** before downloading a single byte of HTML!
2. **Verify Strict Temporal Causality Before Downloading HTML:**
   - Find a pair of distinct digests `(cap_before, cap_after)` where:
     - `cap_before.timestamp <= serp_M_date` (within 90 days before `M`), AND
     - `serp_M_date < cap_after.timestamp <= serp_M_plus_1_date` (edit occurred strictly between `M` and `M+1`!).
   - Also keep `no_edit` pairs (same digest across `M` and `M+1`) tagged as `edit_category="no_edit"` for controls!
3. **Fallback to Common Crawl Monthly CDX Index (FREE):**
   - If Wayback has no bracketed pair for a URL, query `https://index.commoncrawl.org/CC-MAIN-{crawl_id}-index?url={url}&output=json` for the crawls bracketing `M` and `M+1`, and fetch the exact WARC byte range (`Range: bytes={offset}-{offset+length-1}`) from `https://data.commoncrawl.org/{filename}`.
4. **Fetch Raw HTML Cleanly:**
   - For Wayback captures, **ALWAYS use the `id_` URL**:
     `https://web.archive.org/web/{timestamp}id_/{original_url}`
   - Pass BOTH `before_html` and `after_html` through `hygiene.py`.
   - **Discard immediately** if either snapshot is `quarantined` (`bot_block`, `soft_404`, `js_shell`, `login_wall`).
   - Store verified pairs in `rs_page_versions` and `rs_edit_events`.

### Task 2.5 — Structured Edit Diff Feature Extractor (`src/aeo/ranksim/edit_features.py`)
For every verified `(before_version, after_version, query)` in `rs_edit_events`, compute:
1. **Deterministic Structural & Relevance Diffs (`$0`):**
   - `pct_text_changed` (token Jaccard / SequenceMatcher ratio on clean `main_text`)
   - `delta_word_count`, `word_count_ratio` (`after / max(before, 1)`)
   - `title_changed` (bool), `delta_bm25_title` (for `query`)
   - `h1_changed` (bool), `delta_bm25_h1`
   - `delta_h2_count`, `delta_bm25_headings`, `delta_bm25_body`, `delta_bm25f`
   - `delta_topic_coverage`, `delta_originality`, `delta_readability`
   - `delta_table_count`, `added_faq` (bool), `added_schema_types` (list, e.g., `FAQPage`, `SoftwareApplication`, `Product`)
   - `delta_internal_links`, `delta_external_links`, `updated_date_refreshed` (bool)
   - `delta_embedding_query_cosine` (using local dense embeddings)
   - `predicted_ranker_score_delta` (score difference predicted by our current LambdaMART ranker!)
2. **Cheap LLM Edit Taxonomy & Semantic Relevance Delta (OpenRouter / DeepSeek, cached by `(before_sha256, after_sha256, query)`):**
   - Skip if `pct_text_changed < 0.02` (cosmetic noise).
   - Send a compact unified diff of `title`, `h1`, `headings`, and changed body paragraphs (`<= 2,000` tokens) to `deepseek/deepseek-chat` via `OpenRouterLlm` (`temperature=0`):
     - Return strict JSON:
       ```json
       {
         "edit_category": "content_expansion | title_h1_retargeting | table_faq_schema | freshness_refresh | pruning | template_redesign | cosmetic_noise",
         "intent_alignment_delta": -1.0 to 1.0,
         "specificity_depth_delta": -1.0 to 1.0,
         "before_relevance": 0.0 to 1.0,
         "after_relevance": 0.0 to 1.0,
         "summary": "one sentence describing the substantive change"
       }
       ```
   - Estimated cost for 1,500 real edit diffs on DeepSeek: **`< $3` USD**.

### Task 2.6 — Free First-Party Google Search Console Importer (`src/aeo/ranksim/gsc_import.py`)
If `GSC_CREDENTIALS_JSON` or a CSV export (`Date,Query,Page,Clicks,Impressions,CTR,Position`) is provided:
- Import up to 16 months of daily Google Search Console rows into `rs_serp_snapshots` (`provider="gsc"`).
- Support matching SmartCrew's real Git/CMS deploy history (or Wayback digests) against 14-day pre-edit vs. 14-to-28-day post-edit average GSC position & CTR to create **zero-noise first-party `rs_edit_events`**!

### Phase 2 Acceptance Check
```bash
python -m aeo.ranksim mine-edits --panel data/panel_keywords.csv --months 12 --dry-run
# After confirming cost <= $25 and getting user approval if > $20:
python -m aeo.ranksim mine-edits --panel data/panel_keywords.csv --months 12 --max-usd 25
```
- Deliver a clean summary report:
  - Total monthly SERPs stored, total mover events detected, total matched controls.
  - Archive hit rate (% of candidates with valid clean before/after HTML).
  - Total clean verified `rs_edit_events` mined (target: **>= 300–1,000+ clean edit events**).
  - Breakdown of `edit_category` vs. mean `rank_delta` (first empirical look at **what edits actually moved Google** in this category!).

---

## 4. Phase 3 — Live Anti-Rot Rolling Capture Engine (Repeatable Workflow, `$3–$8/mo`)

**Objective:** Turn Grok Bot's always-on cloud computer into a zero-rot rolling capture machine that runs automatically every 14 days, keeping data fresh, capturing live page edits on the exact day they appear, and measuring Google's true noise ceiling.

### Task 3.1 — DataForSEO Standard Queue Adapter (`src/aeo/ranksim/serp.py`)
Add `DataForSeoStandardProvider` alongside the existing live adapter:
- **Post tasks:** `POST https://api.dataforseo.com/v3/serp/google/organic/task_post` (batch up to 100 tasks per HTTP call; `location_code=2840`, `language_code="en"`, `device="desktop"`, `depth=10`).
- **Poll & retrieve:** `GET /v3/serp/google/organic/tasks_ready` -> `GET /v3/serp/google/organic/task_get/advanced/{id}`.
- **Cost:** **`$0.60` per 1,000 top-10 SERPs** (real-time uncached Google crawl, ~15–45 min turnaround).
- Log actual DataForSEO `cost` field from every API response into `data/spend_ledger.jsonl` and abort immediately if cumulative spend approaches `RANKSIM_TOTAL_BUDGET_USD`.

### Task 3.2 — Atomic `ranksim sweep` Command (`src/aeo/ranksim/sweep.py`)
One single idempotent command that guarantees **zero SERP-to-HTML time skew**:
```bash
python -m aeo.ranksim sweep --panel data/panel_keywords.csv --max-usd 10
```
Exact atomic sequence:
1. Create a new `snapshot_id` (`YYYY-MM-DD-sweep`).
2. Submit panel queries to DataForSEO Standard Queue (`--dry-run` verifies cost; 800 queries ≈ `$0.48`!).
3. Retrieve completed SERPs and write to `rs_serp_snapshots`.
4. **Same-day HTML fetch:** Immediately fetch all unique top-10 URLs with polite async `httpx` (`If-None-Match` / `If-Modified-Since`), run `hygiene.py`, compress with `zstd`, and store new versions in `rs_page_versions` (`html_age_days=0.0`).
   - For `403`/blocked URLs, do NOT fabricate HTML; optionally look up the newest Common Crawl capture within 45 days and tag `html_source="common_crawl"` + exact `html_age_days`.
5. **Automatic Live Edit Detection:**
   - Compare every fetched URL's `main_text_sha256` against its previous clean version from `rs_page_versions`.
   - Whenever `main_text_sha256` changed (`pct_text_changed >= 0.03`), create a live `rs_edit_events` record (`source="live_sweep"`) and fill in `rank_after` / `rank_after_28d` on previously detected edits!
6. **Incremental Domain Authority Refresh:**
   - Query DataForSEO Backlinks Summary (`authority.py`, `$0.024`/domain) **ONLY** for unique domains with no record or `dfs_updated_at > 90 days ago`.
   - Sync latest monthly Common Crawl Web Graph (`cc-graph --release latest --sync`) if a newer monthly release is published (`$0`).
7. **Hash-Cached DeepSeek Judge:**
   - Run `judge.py` (`llm_relevance`) + page-type tagging via `OpenRouterLlm` (`deepseek/deepseek-chat`) **ONLY** for `(query, main_text_sha256)` pairs not already in disk cache.
8. **Optional R2 Backup:** If `RANKSIM_R2_BUCKET` is configured, sync compressed `zstd` WARC/Parquet archives to Cloudflare R2 (`$0.015/GB/mo`, `$0` egress) so local VM disk stays tiny.

### Task 3.3 — Initial Calibration & Repeatable Grok Bot Schedule
1. **Calibration Pair (Week 1):** Run `ranksim sweep` on **Day 1** and again on **Day 7** (~`$1.00` total for 800 queries × 2 sweeps!).
   - Run `python -m aeo.ranksim noise <day1.csv> <day7.csv>` to establish Google's **true empirical noise ceiling** (pairwise agreement, top-1 stability, mean rank drift).
2. **Ongoing Biweekly Routine (Grok Bot Scheduled Task):**
   - Schedule `ranksim-live-tracker` every **14 days** (and manually trigger 7 days after any confirmed Google Core Update).
   - After each sweep, automatically run Phase 4 evaluation and post a concise 10-line report to the user (new edits detected, spend so far, current held-out pairwise accuracy, and any SmartCrew rank moves).

---

## 5. Phase 4 — Model Training, Feature Ablations & Edit-Outcome Validation

**Objective:** Prove rigorously (with zero leakage and zero overfitting) which Category Web & data signals move held-out accuracy past `0.70` pairwise, and train/evaluate an **Edit-Outcome Predictor** that tells users which edits actually work.

### Task 4.1 — Upgrade LambdaMART with Recency Decay & Consensus Filtering (`src/aeo/ranksim/lambdamart.py`)
1. **Recency Sample Weights:**
   - Weight each query group by `w = 0.5 ** (age_days / 75.0)` (75-day half-life) and drop snapshots older than 180 days (or pre-major Core Update when newer sweeps exist).
2. **Consensus Pair Filtering:**
   - When multiple sweeps exist within 21 days for the same query, compute consensus rank (median position) and exclude or down-weight unstable pairs that flip across consecutive weekly sweeps.
3. **Strict Dual Holdout Evaluation (No Cheating!):**
   - **Query-grouped CV** (5-fold grouped by `query`, or LOO for `< 50` queries) — tests generalization to unseen queries.
   - **Niche / Domain-grouped CV** (train on Niches 2–4, evaluate on Niche 1 / SmartCrew) — tests whether the ranker learns *real ranking mechanics* rather than memorizing domain names!
4. **Mandatory Feature Ablation Report (`docs/ABLATION_RESULTS.md`):**
   Run and record exact held-out **Pairwise Accuracy, NDCG@10, Spearman, Top-3 Hit Rate, and High-Gap Confidence Accuracy** at every incremental tier:
   - **Tier 0:** Current 34 features (baseline).
   - **Tier 1:** + Local dense embeddings (`all-MiniLM-L6-v2`) replacing hashing embeddings.
   - **Tier 2:** + Free Common Crawl Web Graph (`cc_log_pagerank`, `cc_log_hc`).
   - **Tier 3:** + Full Category Web features (`cat_internal_pagerank`, `cat_cross_domain_inlinks`, `cat_anchor_bm25`, `site_focus`, `site_radius`, `category_cluster_coverage`, `domain_archetype`, `cannibalization_score`).
   - **Tier 4:** + Cached DataForSEO Backlinks (`authority`, `referring_domains`).
   - **Tier 5:** + DeepSeek `llm_relevance` + structured intent/page-type features.
   - **Keep ONLY features that improve held-out CV cleanly**; drop anything that hurts or adds variance!

### Task 4.2 — Edit-Outcome Backtest & Delta Model (`src/aeo/ranksim/edit_eval.py`)
Close Section 4 of `ACCURACY_PLAN.md` with two real benchmarks on `rs_edit_events` (excluding `in_core_update_window=True` and `|domain_median_delta| >= 3` confounders for clean attribution):

1. **Benchmark A — Counterfactual Ranker Test:**
   - Take every verified real edit `(url_before, url_after, query)` from `rs_edit_events`.
   - Score `before_html` and `after_html` using a LambdaMART model trained **strictly on earlier snapshots & other domains**.
   - Measure **Directional Edit Accuracy**: when real Google moved the page `>= +3` vs `<= -3`, how often did our ranker's predicted score move in the exact same direction?
   - Report overall accuracy, precision on high-confidence predicted wins, and ROC-AUC separating real climbers from matched flat controls.
2. **Benchmark B — Direct Edit-Delta Predictor:**
   - Train a regularized LightGBM model directly on `diff_features_json + pre_edit_rank + category_web_context` to predict:
     - `P(rank_improves >= 2)` (binary classifier)
     - `expected_rank_delta` (regression, Huber loss)
   - Evaluate with a **strict temporal split** (train on months 1–9, validate on months 10–12 + live sweeps — zero future leakage!).
   - Extract SHAP / feature gain rankings to publish **"What Edits Actually Work in This Category"** (e.g., adding structured comparison tables vs. title retargeting vs. word-count fluff vs. internal linking from high-PageRank hubs).
3. **Surface Edit Evidence in the UI (`/check` and `/web`):**
   - In `/check` (pre-publish draft scorer): show BOTH the LambdaMART predicted rank delta AND the Edit-Delta model's estimated win probability backed by similar real historical edits observed in this category!
   - In `/web`: allow toggling "Historical Winning/Losing Edits" on the Category Web graph so users visually see which edited pages pulled up their cluster.

---

## 6. Budget Ledger & Stop-Limits (12-Month `$300` Cap)

Track every paid API call in `data/spend_ledger.jsonl` (`timestamp, provider, endpoint, items, actual_usd, cumulative_usd`).

| Budget Line | Target Cap | Notes |
| --- | --- | --- |
| Phase 0 & 1 (Common Crawl Web Graph, local embeddings, Category Web crawl, `/web` UI) | **`$0`** | 100% free open data + polite local crawl |
| Phase 2 — DataForSEO Labs Historical SERPs (800 queries × 12 mo) | **`$15–$25`** | `$0.00012`/monthly SERP; dry-run first |
| Phase 2 — Wayback CDX + Common Crawl HTML diffs + GSC import | **`$0`** | Strict `<= 20 req/min` on Wayback + `id_` suffix |
| Phase 3 — DataForSEO Standard Queue Rolling Panel (800 queries × 26 biweekly sweeps + Day-7 check) | **`$20–$40`** | `$0.60`/1,000 SERPs; balance never expires |
| Phase 3 — DataForSEO Backlinks Summary (unique domains, cached 90d) | **`$60–$80`** | `$0.024`/domain; only query unique domains |
| Phase 2 & 3 — OpenRouter / DeepSeek (`judge.py` + edit classifier) | **`$40–$60`** | Cached by `(query, content_sha256)` |
| Storage (Cloudflare R2 `zstd` archives, optional backup VPS) | **`$50–$80`** | Optional until corpus exceeds local disk |
| **Reserve / Buffer** | **`$25–$55`** | Only used after user approval |
| **HARD CEILING** | **`$300`** | **Code MUST refuse paid calls if ledger >= `$300`** |

---

## 7. Execution Order & Definition of Done Checklist

Execute phases strictly in order. Open one clean PR (or commit per phase on a feature branch `feat/category-web-and-edit-engine`), run `pytest` after every change, and post a crisp checkpoint summary to the user before crossing any spend gate.

- [ ] **Checkpoint 0 (`$0`):** Versioned schema (`store.py`), HTML quarantine/hygiene (`hygiene.py`), Common Crawl Web Graph (`cc_graph.py`), unit tests passing, baseline ablation logged.
- [ ] **Checkpoint 1 (`$0`):** Category Web crawler (`category_web.py`) populated across SmartCrew + category competitors, local dense embeddings wired, interactive `/web` explorer verified in browser with screenshots.
- [ ] **Approval Gate 1:** Present `mine-edits --dry-run` cost estimate (`~$5–$25`) + keyword panel to user before calling DataForSEO Historical SERPs.
- [ ] **Checkpoint 2 (`<= $30`):** Historical Edit Miner finished; `>= 300` clean verified `(before, after, rank_delta)` edit events + matched controls stored in `rs_edit_events`; empirical "what edits worked" breakdown generated.
- [ ] **Approval Gate 2:** Confirm ongoing biweekly spend budget (`~$2–$5/mo`) before enabling scheduled `ranksim sweep`.
- [ ] **Checkpoint 3:** Day-1 + Day-7 live sweeps completed; Google noise ceiling measured via `ranksim noise`; biweekly Grok Bot routine active.
- [ ] **Checkpoint 4:** Full ablation table (`docs/ABLATION_RESULTS.md`) published; held-out pairwise accuracy + domain-disjoint CV + temporal directional edit accuracy verified; `/web` and `/check` updated with live edit evidence; all `pytest` suites green.
