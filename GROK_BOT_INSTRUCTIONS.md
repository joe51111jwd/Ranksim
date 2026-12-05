# Grok Bot Autonomous Execution Playbook: `Ranksim` Category Web & Anti-Rot Edit-Outcome Engine

> **Target Repository:** `joe51111jwd/Ranksim`  
> **Runtime Platform:** **Grok Bot** (persistent cloud computer with terminal, filesystem, browser, GitHub integration, and repeatable scheduled workflows).  
> **Approved Upfront Authorization:** **`$125` USD** (`$100` DataForSEO + `$25` OpenRouter + `$0` Cloudflare R2 free tier)  
> **12-Month Hard Budget Ceiling:** **`$250` USD** (Phases 0 & 1 cost **`$0`**; code enforces hard stop at `$250`).  
> **All Design Decisions Locked:** Zero open questions — niches, vendor accounts, exact endpoints, verified Dec 2026 Google Core Update windows (`data/google_updates.json`), and spend caps are finalized below.
>
> **Primary Goals:**
> 1. Build and **visually expose** the complete **Category Web** (`/web`) — all pages, sitemaps, internal links, cross-domain links, web-wide authority, semantic neighborhoods, and SERP competition edges connected in one inspectable interactive graph.
> 2. Mine **real edit-to-rank causal data FAST** (days, not months) using a **two-track anti-rot architecture**:
>    - **Track A (Fast Historical Bootstrap):** DataForSEO Labs Historical SERPs (`$0.00012`/monthly SERP) + free Wayback Machine CDX (`collapse=digest`, raw `id_` fetches) + Common Crawl monthly archives (plus optional first-party GSC if supplied later — never blocks).
>    - **Track B (Live Rolling Engine):** Automated biweekly DataForSEO Standard Queue sweeps (`$0.60`/1,000 SERPs) + atomic same-day HTML fetches + `content_sha256` edit diffing + exponential recency decay.
> 3. Push `Ranksim` held-out leave-one-query-out **pairwise accuracy past `0.70`**, verify **domain-disjoint generalization** across 4 B2B SaaS verticals, and validate **directional edit-outcome accuracy** on real observed competitor edits.

---

## 0. Accounts to Create / Fund, Grok Bot Roles & Hard Guardrails

### 0.1 Exact Accounts & Funding Authorization (Do This Once Before Phase 2)
*Note: Phases 0 and 1 require **`$0`** and NO paid accounts. Start coding Phases 0–1 immediately; create and fund these accounts once Phase 1 is verified:*

| # | Vendor | Account Action | Exact Deposit | Verified Dec 2026 Pricing & Terms |
| --- | --- | --- | --- | --- |
| 1 | **DataForSEO** (`https://app.dataforseo.com/`) | Create pay-as-you-go API account (no subscription) | **`$100`** *(minimum is `$50`; `$100` covers Historical SERPs + 12 mo biweekly SERPs + ~1,500–2,000 unique domain backlinks)* | • Balance **never expires**.<br>• **`$100/mo` Backlinks commitment was REMOVED July 1, 2026** — SERP Standard Queue (`$0.60`/1k), Labs Historical SERPs (`$0.00012`/SERP), and Backlinks Summary (`$0.024`/domain) all draw from this single balance. |
| 2 | **OpenRouter** (`https://openrouter.ai/`) | Create account, generate API key with a `$25` credit limit | **`$25`** | • Use **`deepseek/deepseek-v4.1-flash-1017`** (`~ $0.09–$0.15` / 1M input, `$0.18–$0.60` / 1M output, 1M context).<br>• Covers ~25k–50k hash-cached `(query, page)` judge scores + edit-diff classifications for ~12 months. |
| 3 | **Cloudflare R2** (`https://dash.cloudflare.com/`) | Create R2 bucket `ranksim-archive` (S3-compatible API token) | **`$0`** | • **Free tier:** 10 GB/month storage (~60–80 GB raw HTML compressed with `zstd`), 1M writes, 10M reads, **`$0` egress**.<br>• Beyond 10 GB: `$0.015`/GB-month (`100 GB` compressed ≈ `$1.35/mo`). |
| 4 | **Common Crawl + Wayback CDX** | No account or API key required | **`$0`** | • Public open datasets (`data.commoncrawl.org`, `index.commoncrawl.org`, `web.archive.org`). |

- **Upfront Cash Authorized:** **`$125`** (`$100` DataForSEO + `$25` OpenRouter + `$0` R2).
- **12-Month Hard Stop Ceiling:** **`$250`** (only request a top-up from the user if DataForSEO or OpenRouter balance drops below `$10` after delivering Phase 4 results).

### 0.2 Recommended Grok Bot Configuration
Grok Bot runs on one shared persistent cloud computer per user account and performs best with **narrow roles**, **explicit workflows**, and **clear approval gates**. Run sequentially with one orchestrator bot or split across **four dedicated named bots** sharing `/workspace/Ranksim`:

| Bot Name | Narrow Role | Phases Owned | Cadence |
| --- | --- | --- | --- |
| `ranksim-web-builder` | Schema, HTML hygiene, Common Crawl Web Graph, Category Web crawler, and interactive `/web` UI | Phases 0 & 1 | One-time build + monthly graph refresh |
| `ranksim-edit-miner` | 4-niche 800-query panel, DataForSEO Historical SERPs, Wayback/CC historical HTML diffs, edit feature extraction | Phase 2 | Fast bootstrap (2–5 days), re-run per new niche |
| `ranksim-live-tracker` | Biweekly atomic `ranksim sweep` (DataForSEO Standard Queue + same-day HTML + sitemap diffs + hash-cached DeepSeek judge) | Phase 3 | Scheduled every 14 days (+ Day 1 & Day 7 calibration) |
| `ranksim-model-eval` | LambdaMART recency/consensus training, feature ablations, edit-delta model, regression tests, PRs & reports | Phase 4 | After every phase & every biweekly sweep |

### 0.3 Hard Safety, Cost & Truthfulness Guardrails (NEVER VIOLATE)
1. **Mandatory Spend Guardrails:**
   - **Never** send paid API requests until you run `--dry-run`, print exact request counts and estimated USD cost, and verify it is under `RANKSIM_MAX_RUN_USD`.
   - Record actual API cost from every response into `data/spend_ledger.jsonl`. Code **MUST abort** if cumulative spend reaches `RANKSIM_TOTAL_BUDGET_USD` (`$250`).
   - **Pause and ask the user for approval** before any single command estimated to cost **`> $20`**, before any top-up beyond the initial **`$125`**, and before pushing directly to `main` (use feature branch `feat/category-web-and-edit-engine` + PRs).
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
   - **December 2026 Core Update Watch:** Google preannounced the December 2026 Core Update on `2026-11-24` (already recorded in `data/google_updates.json`). Before running live calibration sweeps, check `https://status.search.google.com/products/rGHU1u87FJnkP6W2GwMi/history`; update `end_date` in `data/google_updates.json` once Google marks rollout complete, and schedule a clean post-rollout sweep 7 days after completion.

### 0.4 Workspace Bootstrap (Run Once First)
```bash
git clone https://github.com/joe51111jwd/Ranksim.git /workspace/Ranksim
cd /workspace/Ranksim
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pip install trafilatura duckdb "httpx[http2]" simhash sentence-transformers zstandard boto3
pytest
```

Local `.env` configuration (never commit):
```bash
# Paid APIs (funded before Phase 2 / Phase 3)
DATAFORSEO_LOGIN=""
DATAFORSEO_PASSWORD=""
OPENROUTER_API_KEY=""
RANKSIM_LLM_MODEL="deepseek/deepseek-v4.1-flash-1017"
RANKSIM_AUTHORITY="dataforseo"

# Hard spend limits enforced in code
RANKSIM_MAX_RUN_USD="20.0"
RANKSIM_UPFRONT_AUTH_USD="125.0"
RANKSIM_TOTAL_BUDGET_USD="250.0"

# Cloudflare R2 (free up to 10 GB compressed ~ 60-80 GB raw HTML)
RANKSIM_R2_BUCKET="ranksim-archive"
RANKSIM_R2_ENDPOINT=""
RANKSIM_R2_ACCESS_KEY_ID=""
RANKSIM_R2_SECRET_ACCESS_KEY=""

# Optional free first-party Google Search Console (pipeline never blocks if empty)
GSC_CREDENTIALS_JSON=""
GSC_SITE_URL="sc-domain:smartcrewhq.com"
```

---

## 1. Phase 0 — Zero-Cost Anti-Rot Foundation (`$0`, Day 1)

**Objective:** Fix `Ranksim`'s core storage limitation (versioned HTML so edits are never overwritten), add clean HTML hygiene/quarantine, wire the free **Common Crawl Monthly Web Graph** (145.6M domains, PageRank + Harmonic Centrality), register `deepseek/deepseek-v4.1-flash-1017` rates in `llm.py`, and verify baseline tests + held-out accuracy.

### Task 0.1 — Upgrade Storage Schema (`src/aeo/ranksim/store.py`)
Keep existing tables backward-compatible so all current tests pass, and add five new anti-rot tables:

1. **`rs_snapshots`**
   - `snapshot_id` (String PK, e.g., `2026-12-05T00Z-panel-v1`)
   - `kind` (`live_sweep`, `historical_backfill`, `gsc_import`)
   - `provider` (`dataforseo_standard`, `dataforseo_historical`, `gsc`, `manual`)
   - `location_code` (Integer, default `2840` = US), `device` (`desktop`), `language_code` (`en`)
   - `captured_at` (DateTime UTC), `notes` (Text)
2. **`rs_serp_snapshots`**
   - `id` (PK), `snapshot_id` (FK -> `rs_snapshots`), `query` (indexed), `niche` (String 64, indexed), `position` (Integer), `url` (normalized), `domain`, `title`, `snippet`, `serp_features_json` (JSON: `ai_overview`, `paa`, `video`, `local_pack`, `forum_pack`), `observed_date` (String `YYYY-MM-DD`, indexed)
3. **`rs_page_versions`** (immutable append-only HTML/text versions — **never overwrite!**)
   - `id` (PK), `url` (indexed), `canonical_url`, `domain` (indexed), `snapshot_id` (nullable FK)
   - `captured_at` (DateTime UTC, indexed), `http_status` (Integer)
   - `html_source` (`live_crawl`, `wayback_id`, `common_crawl`, `saved_html`)
   - `html_age_days` (Float — `0.0` for same-day live fetches)
   - `quarantine_status` (`clean`, `soft_404`, `bot_block`, `js_shell`, `login_wall`, `thin`, `error`)
   - `raw_html_zstd` (LargeBinary, nullable) + `storage_uri` (String, optional R2 key)
   - `raw_html_sha256` (String 64), `main_text_sha256` (String 64, indexed), `simhash64` (String 16)
   - `title`, `h1`, `headings_text`, `main_text` (boilerplate-stripped), `word_count`, `table_count`, `has_faq`, `schema_types_json`, `internal_link_count`, `external_link_count`, `etag`, `last_modified`
4. **`rs_edit_events`** (first-class causal training records)
   - `id` (PK), `url` (indexed), `domain` (indexed), `query` (indexed), `niche` (String 64, indexed)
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
Implement `clean_and_classify_html(url: str, html: str, http_status: int)`:
1. **Quarantine bad fetches before feature extraction:**
   - `bot_block`: Cloudflare ("Just a moment", "cf-browser-verification", "Attention Required"), Akamai/PerimeterX/DataDome/Imperva/CAPTCHA markers, or `http_status in {403, 429, 503}`.
   - `soft_404`: HTTP 200 but title/H1 indicates "404" / "Page Not Found" / "Nothing Found" and clean body `< 150` words.
   - `js_shell`: `<div id="root"></div>` / `<div id="__next"></div>` / "Enable JavaScript" with clean body `< 60` words.
   - `login_wall`: "Sign in to continue" / "Create an account to view" / paywall gates with body `< 120` words.
2. **Separate main body from site chrome:**
   - Extract `main_text` via `trafilatura.extract(html, include_tables=True, include_comments=False, favor_precision=True)` (falling back to existing `extract_html` only when `trafilatura` returns empty on a verified clean short page).
   - Keep full raw BeautifulSoup DOM parsing for `<a href>` extraction so the Category Web distinguishes navigation links (`nav`/`header`/`footer` -> `internal_nav`) from editorial body links (`main`/`article` -> `internal_body`).
3. **Canonicalize & fingerprint cleanly:**
   - Strip tracking params (`utm_*`, `fbclid`, `gclid`, `ref`, `mc_*`), fragments, and duplicate trailing slashes; capture `<link rel="canonical">`.
   - Compute `main_text_sha256` on whitespace-normalized `main_text` (immune to volatile CSRF tokens or sidebar timestamps).
   - Compute 64-bit `simhash64` to flag near-duplicate pages (`hamming_distance <= 3`).

### Task 0.3 — Wire Free Common Crawl Monthly Web Graph (`src/aeo/ranksim/cc_graph.py`)
Common Crawl publishes a free monthly Domain-Level Web Graph (**145.6M domains, 1.7B links**; Nov 25, 2026 release is `cc-main-2026-sep-oct-nov`):
- Base URL: `https://data.commoncrawl.org/projects/hyperlinkgraph/cc-main-2026-sep-oct-nov/domain/cc-main-2026-sep-oct-nov-domain-ranks.txt.gz`
  *(Discover newest release automatically via `https://commoncrawl.github.io/cc-webgraph-statistics/` or `graphinfo.json`.)*
- Reverse domain notation: flip `com.smartcrewhq` -> `smartcrewhq.com` (`".".join(reversed(rev_host.split(".")))`).
- Stream-decompress directly with `httpx` + `gzip` and keep top 2M domains + every domain present in our corpus/competitors in a compact local SQLite/DuckDB lookup (~150 MB).
- Add CLI command: `python -m aeo.ranksim cc-graph --release latest --sync`
- Add two monotone-increasing features in `src/aeo/ranksim/features.py`:
  - `cc_log_pagerank` (`log10(cc_pagerank + 1e-12)`, `None` if absent)
  - `cc_log_hc` (`-log10(cc_hc_rank)`, `None` if absent)

### Task 0.4 — Register DeepSeek V4.1 Flash Rates & Spend Ledger (`src/aeo/ranksim/llm.py`, `src/aeo/ranksim/ledger.py`)
- Add `"deepseek/deepseek-v4.1-flash-1017": (0.15, 0.60)` and `"deepseek/deepseek-v4.1-flash": (0.15, 0.60)` to `LIST_RATES` in `src/aeo/ranksim/llm.py` and set `OPENROUTER_DEFAULT = "deepseek/deepseek-v4.1-flash-1017"`.
- Create `src/aeo/ranksim/ledger.py` that appends every paid API call to `data/spend_ledger.jsonl` and raises `BudgetExceededError` before issuing any call that would cross `RANKSIM_MAX_RUN_USD` or `RANKSIM_TOTAL_BUDGET_USD`.

### Phase 0 Acceptance Check
```bash
pytest
python -m aeo.ranksim cc-graph --release latest --sync
python -m aeo.ranksim evaluate smartcrew/serp.csv
```
- All existing + new unit tests pass.
- Report exact before/after LOO pairwise accuracy on `smartcrew/serp.csv` with `cc_log_pagerank` + `cc_log_hc`.

---

## 2. Phase 1 — Build & Visually Expose the Category Web (`$0`, Days 1–3)

**Objective:** Build the full interconnected **Category Web** across SmartCrew and its category competitors, replace hashing stubs with local dense embeddings, wire Category Web features into the ranker, and build an **interactive `/web` explorer** so anyone can see how every page, site, link, and query connects.

### Task 1.1 — Full-Category Sitemap & Link Web Crawler (`src/aeo/ranksim/category_web.py`)
1. **Seed discovery & archetype tagging:**
   - Load domains from `smartcrew/competitors.csv` + `rs_serp_snapshots` + `smartcrewhq.com`.
   - Classify each domain's `archetype`:
     - `directory`: `g2.com`, `capterra.com`, `softwareadvice.com`, `getapp.*`, `trustradius.com`, `crowdreviews.com`, `sourceforge.net`, `slashdot.org`, `itqlick.com`, `startupstash.com`, `softwr.com`
     - `forum`: `reddit.com`, `facebook.com`, `quora.com`, `linkedin.com`, `youtube.com`
     - `editorial`: media/review publications (e.g., `thedigitalprojectmanager.com`, `forbes.com`, `techradar.com`)
     - `vendor`: direct B2B SaaS competitors (default)
2. **Smart per-host crawl caps (fast + balanced):**
   - `smartcrewhq.com`: **100%** of `sitemap.xml` (including nested sitemap indexes) + BFS depth 4 (cap 2,000 pages).
   - `vendor` competitors: `sitemap.xml` + BFS prioritized by shallow depth and commercial patterns (`/compare/`, `/alternative`, `/features/`, `/solutions/`, `/pricing/`, `/industries/`, `/blog/`), cap **500 pages/host** (configurable up to `2,000`).
   - `directory` & `forum` domains: **DO NOT crawl full sitemaps.** Fetch ONLY URLs appearing in tracked SERPs + 1-hop related category links (cap **100 pages/host**).
3. **Polite async crawl engine:**
   - `asyncio` + `httpx.AsyncClient(http2=True)`, global `asyncio.Semaphore(25)`, **per-host lock + `1.0s` delay** (respecting `robots.txt` `Crawl-delay`).
   - Send `If-None-Match` / `If-Modified-Since` on recrawls so unchanged pages return `304 Not Modified`.
   - Store clean pages in `rs_page_versions` (`zstd`-compressed) and links in `rs_web_edges` (`internal_body`, `internal_nav`, `cross_domain`).
4. **Local Dense Embeddings & 4th Edge Layer (`semantic_knn`, `$0`):**
   - Embed every clean page's `title + h1 + headings + first 400 words` locally on CPU using `sentence-transformers/all-MiniLM-L6-v2` (cached by `main_text_sha256`).
   - Add top-5 cosine similarity edges (`semantic_knn`, threshold `>= 0.55`) across category pages.
   - Wire upgraded **Category Web features** into `src/aeo/ranksim/features.py`:
     - `cat_internal_pagerank`: internal domain PageRank weighting `internal_body` links 3× higher than `internal_nav` links.
     - `cat_cross_domain_inlinks`: count of distinct category domains linking to this URL/domain.
     - `cat_anchor_bm25`: BM25 over real incoming body anchor texts.
     - `site_focus` & `site_radius`: real dense-embedding cosine to full-sitemap domain centroid.
     - `category_cluster_coverage`: fraction of semantic topic clusters in the category covered by this domain.
     - `link_depth`, `orphan` (zero `internal_body` inlinks excluding homepage), `cannibalization_score` (max cosine similarity to another page on the *same* domain targeting the same query), `domain_archetype` (one-hot/categorical).
- Add CLI command: `python -m aeo.ranksim web-crawl --competitors smartcrew/competitors.csv --vendor-cap 500 --directory-cap 100`

### Task 1.2 — Interactive Category Web Visualization (`/web` & `/api/web.json`)
Add two endpoints in `src/aeo/ranksim/serve.py` and render templates in `src/aeo/ranksim/web_ui.py`:
1. **`GET /api/web.json`**:
   - `nodes`: `{id, url, domain, archetype, title, word_count, pagerank, cc_pagerank, depth, orphan, real_best_rank, predicted_best_rank, queries, edit_count, last_rank_delta, cluster_id, x, y}` (precomputed deterministic layout coordinates so 5,000+ nodes render smoothly at 60fps).
   - `edges`: `{source, target, edge_type, anchor, weight}`
   - `domains`: per-domain summary (pages crawled, avg depth, orphans, SERP share of voice, CC PageRank, cluster coverage).
   - `gaps`: semantic topic clusters where `>= 3` competitors have interlinked pages and `smartcrewhq.com` has `0`.
2. **`GET /web`**: Interactive HTML/Canvas Explorer (Cytoscape.js or Sigma.js / D3 Canvas, zero build step):
   - **Visual Encoding:** Color by domain (Client = bright emerald/cyan, Direct Vendors = distinct warm palette, Directories = muted slate, Queries = diamond hub nodes); size by authority / top-10 visibility; dashed red ring for **orphan pages**; green/red halos for **winning/losing historical edits**.
   - **Controls:** Filter by domain/archetype; independent toggles for `Internal Body`, `Internal Nav`, `Cross-Domain`, `SERP Query`, and `Semantic Topic` edges; highlight modes (`Authority`, `Orphans & Depth`, `Category Gaps`, `Winning vs Losing Edits`); instant URL/query search.
   - **Node Inspector Drawer:** Click any node to view real vs. predicted ranks, incoming/outgoing anchors, historical edit timeline (once Phase 2 lands), and one-click links to simulate adding an internal link or open the page in `/check`.
3. Add a prominent top-nav link `<a href="/web">Category Web</a>` on `/` and `/space` in `src/aeo/ranksim/demo.py`.

### Phase 1 Acceptance Check (Verify in Grok Bot's Built-In Browser!)
```bash
python -m aeo.ranksim web-crawl --competitors smartcrew/competitors.csv --vendor-cap 300 --directory-cap 50
python -m aeo.ranksim serve --port 8765
```
- Open `http://127.0.0.1:8765/web` in Grok Bot's browser.
- Verify `/api/web.json` returns `> 500` clean page nodes and `> 2,000` real edges, zero console errors, working layer toggles, and working inspector drawer. Save a screenshot for the checkpoint report.

---

## 3. Phase 2 — Fast Historical Edit-Outcome Miner (`$5–$25` Spend, Days 3–6)

**Objective:** Mine **500–2,000 real, verified `(before_html, after_html, edit_diff -> rank_delta)` causal training examples THIS WEEK** — without waiting 6 months and without wasting money.

### Task 2.1 — Discover REAL Competitors & REAL Searched Keywords (`src/aeo/ranksim/discover_panel.py`, `< $1.00` — ZERO Guessing!)
**HARD RULE: NEVER invent or brainstorm fake queries or guessed competitor lists.** Every competitor domain and every query in `data/panel_keywords.csv` (`query,niche,intent,cluster,monthly_search_volume,source_domain`) MUST come directly from real Google search data:

1. **Start from existing verified SmartCrew repo files (`$0`):**
   - Load all **56 real Google top-10 competitor domains** from `smartcrew/competitors.csv` (`hcss.com`, `trimble.com`, `getonecrew.com`, `projul.com`, `foreman.co`, `exayard.com`, `knowify.com`, `agtek.com`, `fieldwire.com`, `rakenapp.com`, `cmicglobal.com`, `gradelog.com`, `dirtworksoftware.com`, `g2.com`, `capterra.com`, etc.).
   - Load all **150 SmartCrew target queries** from `smartcrew/keywords.csv` as the core of Niche 1 (`civil_dirtworks`).
2. **Discover the REAL overlapping competitors in Google (`POST /v3/dataforseo_labs/google/competitors_domain/live`, `$0.024`/call):**
   - Run on 12 anchor domains (3 per niche below, `location_code=2840`, `language_code="en"`, `limit=25`) → total cost `~$0.29`.
   - Keep the top real SaaS vendor competitors actually overlapping in Google organic search (excluding mega-directories from the keyword-seed list so we pull real buyer software terms, while still keeping directories in the SERP rankings!).
   - Append newly discovered real competitors into `data/discovered_competitors.csv` (`domain,niche,intersections,avg_position,source=dfs_competitors_domain`) so the Category Web crawls the **exact companies actually competing in Google**.
3. **Pull REAL searched keywords with verified US monthly volume (`POST /v3/dataforseo_labs/google/ranked_keywords/live`, `$0.012` + `$0.00012`/item ≈ `2.4¢` per 100 keywords):**
   - For the top 5 real vendor domains in each of the 4 niches (20 domains total × 100 keywords ≈ **`$0.48` total**!), pull their real Google ranked keywords filtered strictly to:
     - `location_code=2840`, `language_code="en"`, `item_types=["organic"]`
     - `keyword_data.keyword_info.search_volume >= 50`
     - Non-support/non-login commercial, category, `best`, `alternative`, `vs`, and `pricing` buyer queries.
   - Deduplicate and select **200 real Google-searched queries per niche** (= **800 verified queries total**):

| Niche ID | Vertical | Count | Verified Anchor Seeds (for `competitors_domain/live` + `ranked_keywords/live`) | Research Purpose |
| --- | --- | --- | --- | --- |
| `civil_dirtworks` | **Heavy Civil, Dirtworks & Excavation Software** | **200** | All **150 queries from `smartcrew/keywords.csv`** + top 50 real volume-verified queries from `hcss.com`, `busybusy.com`, `rakenapp.com` (plus `smartcrew/competitors.csv`) | **Primary product target** & held-out niche benchmark |
| `field_service` | **Residential Field Service Management (FSM) SaaS** | **200** | Top 200 real volume-verified queries from `servicetitan.com`, `housecallpro.com`, `getjobber.com` + their `competitors_domain/live` rivals | **Highest B2B SaaS SEO edit velocity** → richest Wayback HTML diff density |
| `construction_pm` | **General Construction PM, Takeoff & Estimating SaaS** | **200** | Top 200 real volume-verified queries from `procore.com`, `buildertrend.com`, `stackct.com` + their `competitors_domain/live` rivals | **Same directory rivals** (G2, Capterra, SoftwareAdvice, Reddit) + 80+ distinct vendor domains |
| `fleet_cmms` | **Commercial Fleet, Telematics & Maintenance CMMS SaaS** | **200** | Top 200 real volume-verified queries from `samsara.com`, `fleetio.com`, `getmaintainx.com` + their `competitors_domain/live` rivals | **Strict domain-disjoint generalization control** (zero domain overlap with SmartCrew!) |

- Add CLI command: `python -m aeo.ranksim discover-panel --out data/panel_keywords.csv --dry-run` (total discovery cost `< $1.00`, cached on disk).

### Task 2.2 — DataForSEO Labs Historical SERP Puller (`src/aeo/ranksim/historical_serp.py`)
- **Endpoint:** `POST https://api.dataforseo.com/v3/dataforseo_labs/google/historical_serps/live`
- **Verified Pricing:** **`$0.00012` per monthly SERP snapshot** (~`$0.12` per 1,000 monthly SERPs; 800 queries × 12 months = 9,600 SERPs ≈ **`$1.15–$5.00`** total!).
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
- **Concurrency & Caching:** Max 20 concurrent requests; cache raw JSON to `data/cache/dfs_historical/{sha256(payload)}.json`; log exact response `cost` to `data/spend_ledger.jsonl`; always run `--dry-run` first.
- Parse organic items (positions 1–20) + SERP feature flags (`ai_overview`, `paa`, `video`, `forum`) into `rs_snapshots` and `rs_serp_snapshots`.

### Task 2.3 — Rank Mover & Matched Control Detector (`src/aeo/ranksim/edit_miner.py`)
Scan consecutive monthly SERP snapshots `(M, M+1)` across all 800 queries:
1. **Movers:**
   - **Climbers:** Ranked `[4..20]` (or absent/21) in `M`, climbed `>= 3` spots in `M+1` (or entered Top 10).
   - **Droppers:** Ranked `[1..15]` in `M`, dropped `>= 3` spots in `M+1` (or exited Top 10).
2. **1:1 Matched Flat Controls (prevents selection bias!):**
   - For every mover `(query, M -> M+1)`, pick 1 control URL on the exact same `(query, M -> M+1)` with `|rank_delta| <= 1`.
3. **Confounder Controls (using pre-populated `data/google_updates.json`!):**
   - Compute `domain_median_delta(domain, M -> M+1)` across all tracked queries for that domain.
   - Flag `in_core_update_window` from `data/google_updates.json` (verified 2025–2026 dates: Dec 2025 Core, Mar 2026 Spam/Core, May 2026 Core, Jun/Aug/Sep 2026 Spam, Nov 2026 Core, Dec 2026 Core).
   - **Prioritize clean page-specific moves** (`|rank_delta - domain_median_delta| >= 2.5`) and non-update transitions (`Jan–Feb 2026`, `Jul–Aug 2026`, `Oct–Nov 2026`) first!

### Task 2.4 — Free Historical HTML Diff Fetcher (`src/aeo/ranksim/archive_diff.py`)
Run ONLY on the prioritized Mover + Control `(url, M, M+1)` candidates (~1,500–3,000 unique URLs):

1. **Wayback Machine CDX Index FIRST (`$0`):**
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
   - **Strict rate limit:** `<= 20 req/min` (`>= 3.0s` delay, exponential backoff on `429`/`503`, `User-Agent: RanksimResearchBot/1.0 (+https://github.com/joe51111jwd/Ranksim)`).
   - `collapse=digest` drops identical captures so you immediately see which URLs actually changed before downloading HTML.
2. **Strict Temporal Causality Check:**
   - Require `cap_before.timestamp <= serp_M_date` (within 90 days before `M`) AND `serp_M_date < cap_after.timestamp <= serp_M_plus_1_date`.
   - Also keep `no_edit` pairs (same digest across `M` and `M+1`) for controls (`edit_category="no_edit"`).
3. **Common Crawl Monthly CDX Fallback (`$0`):**
   - If Wayback lacks a bracketed pair, query `https://index.commoncrawl.org/CC-MAIN-{crawl_id}-index?url={url}&output=json` for the crawls bracketing `M` and `M+1`, and fetch exact WARC byte ranges (`Range: bytes={offset}-{offset+length-1}`) from `https://data.commoncrawl.org/{filename}`.
4. **Raw Clean HTML Fetch:**
   - **MANDATORY:** Always fetch Wayback HTML via `https://web.archive.org/web/{timestamp}id_/{original_url}` (the `id_` suffix strips Wayback's injected toolbar!).
   - Run `hygiene.py` on BOTH `before_html` and `after_html`; discard immediately if either is `quarantined`.
   - Store clean pairs in `rs_page_versions` and `rs_edit_events`.

### Task 2.5 — Structured Edit Diff Feature Extractor (`src/aeo/ranksim/edit_features.py`)
1. **Deterministic Structural & Relevance Diffs (`$0`):**
   - `pct_text_changed`, `delta_word_count`, `word_count_ratio`
   - `title_changed`, `delta_bm25_title`, `h1_changed`, `delta_bm25_h1`
   - `delta_h2_count`, `delta_bm25_headings`, `delta_bm25_body`, `delta_bm25f`
   - `delta_topic_coverage`, `delta_originality`, `delta_readability`
   - `delta_table_count`, `added_faq`, `added_schema_types`
   - `delta_internal_links`, `delta_external_links`, `updated_date_refreshed`
   - `delta_embedding_query_cosine` (local `all-MiniLM-L6-v2`)
   - `predicted_ranker_score_delta` (current LambdaMART score delta)
2. **Cheap LLM Edit Taxonomy (`deepseek/deepseek-v4.1-flash-1017`, cached by `(before_sha256, after_sha256, query)`):**
   - Skip if `pct_text_changed < 0.02`.
   - Send compact unified diff (`<= 2,000` tokens) with `temperature=0`, returning strict JSON:
     ```json
     {
       "edit_category": "content_expansion | title_h1_retargeting | table_faq_schema | freshness_refresh | pruning | template_redesign | cosmetic_noise",
       "intent_alignment_delta": -1.0,
       "specificity_depth_delta": -1.0,
       "before_relevance": 0.0,
       "after_relevance": 0.0,
       "summary": "one sentence describing the substantive change"
     }
     ```
   - Estimated cost for 1,500 edit diffs on DeepSeek V4.1 Flash: **`< $1.50` USD**.

### Task 2.6 — Optional First-Party Google Search Console Importer (`src/aeo/ranksim/gsc_import.py`)
Implement `python -m aeo.ranksim gsc-import <gsc.csv>` so if SmartCrew's GSC export (`Date,Query,Page,Clicks,Impressions,CTR,Position`) is dropped into `smartcrew/gsc.csv` later, it automatically merges into `rs_serp_snapshots` and joins against Git/Wayback deploy dates. **Do not wait or block on GSC** — proceed straight to Phase 3!

### Phase 2 Acceptance Check
```bash
python -m aeo.ranksim mine-edits --panel data/panel_keywords.csv --months 12 --dry-run
python -m aeo.ranksim mine-edits --panel data/panel_keywords.csv --months 12 --max-usd 20
```
- Deliver summary report: monthly SERPs stored, movers & controls detected, Wayback/CC hit rate, total clean verified `rs_edit_events` (target: **`>= 300–1,000+`**), actual USD spent, and initial empirical table of `edit_category` vs. mean `rank_delta`.

---

## 4. Phase 3 — Live Anti-Rot Rolling Capture Engine (Repeatable Workflow, `~$2–$5/mo`)

**Objective:** Run an automated biweekly zero-rot sweep on Grok Bot's persistent cloud computer so the dataset stays permanently aligned with current Google.

### Task 3.1 — DataForSEO Standard Queue Adapter (`src/aeo/ranksim/serp.py`)
Add `DataForSeoStandardProvider`:
- **Post tasks:** `POST https://api.dataforseo.com/v3/serp/google/organic/task_post` (batches of 100 tasks; `location_code=2840`, `language_code="en"`, `device="desktop"`, `depth=10`).
- **Retrieve:** `GET /v3/serp/google/organic/tasks_ready` -> `GET /v3/serp/google/organic/task_get/advanced/{id}`.
- **Verified Cost:** **`$0.60` per 1,000 top-10 SERPs** (800-query sweep = **`$0.48` per sweep!**).
- Log actual response `cost` to `data/spend_ledger.jsonl`.

### Task 3.2 — Atomic `ranksim sweep` Command (`src/aeo/ranksim/sweep.py`)
```bash
python -m aeo.ranksim sweep --panel data/panel_keywords.csv --max-usd 15
```
Exact atomic sequence (guarantees zero SERP-to-HTML time skew):
1. Check `https://status.search.google.com/products/rGHU1u87FJnkP6W2GwMi/history`; tag whether a Google Core/Spam Update is currently rolling out.
2. Create `snapshot_id` (`YYYY-MM-DD-sweep`) and submit the 800-query panel to DataForSEO Standard Queue (`~$0.48`).
3. Write returned top-10 organic SERPs + SERP feature flags into `rs_serp_snapshots`.
4. **Same-day HTML fetch:** Immediately fetch all unique top-10 URLs via polite async `httpx` (`If-None-Match` / `If-Modified-Since`), run `hygiene.py`, compress (`zstd`), and write to `rs_page_versions` (`html_age_days=0.0`).
   - For `403`/blocked URLs, do NOT fabricate HTML; optionally pull the newest Common Crawl capture within 45 days and stamp `html_source="common_crawl"` + exact `html_age_days`.
5. **Automatic Live Edit Detection:** Compare each URL's `main_text_sha256` against its previous clean version; whenever `pct_text_changed >= 0.03`, log a live `rs_edit_events` row (`source="live_sweep"`) and backfill `rank_after` / `rank_after_28d` on previously logged live edits.
6. **Incremental Domain Authority Refresh:**
   - Query DataForSEO Backlinks Summary (`authority.py`, `$0.024`/domain) **ONLY** for unique domains missing a score or `dfs_updated_at > 90 days ago`. (First sweep across ~1,500 unique vendor/editorial domains ≈ **`$36`**; run in batches capped at `$20`/batch with approval!)
   - Sync latest monthly Common Crawl Web Graph (`cc-graph --release latest --sync`, `$0`).
7. **Hash-Cached DeepSeek Judge:** Run `judge.py` (`llm_relevance` + page archetype verification) via `deepseek/deepseek-v4.1-flash-1017` **ONLY** for `(query, main_text_sha256)` pairs not already in disk cache.
8. **R2 Archive Sync:** Sync compressed `zstd` HTML/Parquet snapshots to Cloudflare R2 (`ranksim-archive`, free up to 10 GB compressed).

### Task 3.3 — Calibration & Repeatable Schedule
1. **Initial Calibration Pair:** Run `ranksim sweep` on **Day 1** and **Day 7** (`~$0.96` total in SERP costs!), then run `python -m aeo.ranksim noise <day1.csv> <day7.csv>` to measure Google's empirical noise ceiling.
   - *December 2026 Core Update Rule:* Once Google marks the December 2026 Core Update complete, trigger a clean post-rollout sweep 7 days later so baseline weights reflect post-update Google.
2. **Ongoing Biweekly Grok Bot Routine:** Run `ranksim sweep` every **14 days** (~`$0.48` SERPs + ~`$1–$2` incremental LLM/backlinks per sweep), re-run Phase 4 evaluation, and post a crisp 10-line status update to the user.

---

## 5. Phase 4 — Model Training, Feature Ablations & Edit-Outcome Validation

**Objective:** Prove cleanly (zero leakage, zero overfitting) which Category Web & authority features move held-out pairwise accuracy past `0.70`, and validate the **Edit-Outcome Predictor**.

### Task 4.1 — Upgrade LambdaMART (`src/aeo/ranksim/lambdamart.py`)
1. **Recency Sample Weights:** Weight query groups by `w = 0.5 ** (age_days / 75.0)` (75-day half-life); drop snapshots older than 180 days when fresher sweeps exist.
2. **Consensus Pair Filtering:** Across adjacent sweeps within 21 days, use median consensus rank and down-weight pairs that flip between consecutive weeks.
3. **Strict Dual Holdout CV:**
   - **Query-grouped 5-fold CV** across all 800 queries (tests unseen queries).
   - **Niche/Domain-disjoint CV:** Train strictly on `field_service + construction_pm + fleet_cmms` (600 queries) and evaluate on `civil_dirtworks` (SmartCrew's 200 queries) — proves real ranking generalization rather than domain memorization!
4. **Publish Full Feature Ablation Table (`docs/ABLATION_RESULTS.md`):**
   Record held-out **Pairwise Accuracy, NDCG@10, Spearman, Top-3 Hit Rate, and High-Gap Confidence Accuracy** at every tier:
   - **Tier 0:** Baseline 34 features.
   - **Tier 1:** + Local dense embeddings (`all-MiniLM-L6-v2`).
   - **Tier 2:** + Free Common Crawl Web Graph (`cc_log_pagerank`, `cc_log_hc`).
   - **Tier 3:** + Full Category Web features (`cat_internal_pagerank`, `cat_cross_domain_inlinks`, `cat_anchor_bm25`, `site_focus`, `site_radius`, `category_cluster_coverage`, `domain_archetype`, `cannibalization_score`).
   - **Tier 4:** + Cached DataForSEO Backlinks (`authority`, `referring_domains`).
   - **Tier 5:** + DeepSeek V4.1 Flash `llm_relevance` + intent/archetype signals.
   - **Keep ONLY features that improve held-out CV cleanly.**

### Task 4.2 — Edit-Outcome Backtest & Delta Model (`src/aeo/ranksim/edit_eval.py`)
Evaluate cleanly on `rs_edit_events` (filtering out `in_core_update_window=True` and `|domain_median_delta| >= 3` confounders for clean page-level attribution):

1. **Benchmark A — Counterfactual Ranker Test:**
   - Score `before_html` and `after_html` from real observed edits using a LambdaMART model trained **strictly on earlier snapshots & other domains**.
   - Report **Directional Edit Accuracy** (when Google moved a page `>= +3` vs. `<= -3` after an edit, how often did our ranker move in the right direction?) + ROC-AUC separating real climbers from matched flat controls.
2. **Benchmark B — Direct Edit-Delta Model:**
   - Train a regularized LightGBM model on `diff_features_json + pre_edit_rank + category_web_context` to predict `P(rank_improves >= 2)` and `expected_rank_delta`.
   - Evaluate on a **strict temporal split** (train on earlier months, validate on newest months + live sweeps).
   - Publish SHAP / gain feature importances in `docs/EDIT_OUTCOME_FINDINGS.md` ("What Edits Actually Work in B2B SaaS / Civil Construction SEO").
3. **Wire Evidence into `/check` and `/web`:**
   - In `/check`: display BOTH LambdaMART's predicted rank delta AND the Edit-Delta model's estimated win probability backed by similar real observed edits in the category.
   - In `/web`: enable the "Historical Winning vs. Losing Edits" overlay so users can visually inspect how page edits and internal links moved nodes across the Category Web.

---

## 6. Verified Spend Ledger & Stop-Limits (`$125` Upfront / `$250` 12-Month Cap)

| Budget Line | Upfront Allocation | 12-Month Ceiling | Verified Unit Pricing |
| --- | --- | --- | --- |
| Phase 0 & 1 (Common Crawl Web Graph, local embeddings, Category Web crawl, `/web` UI) | **`$0`** | **`$0`** | Free open data + polite local crawl |
| Phase 2 — DataForSEO Labs Historical SERPs (800 queries × 12 mo) | **`~$2–$5`** *(from `$100` DFS balance)* | **`$15`** | `$0.00012` / monthly SERP |
| Phase 2 — Wayback CDX + Common Crawl HTML diffs | **`$0`** | **`$0`** | Free (`<= 20 req/min` + `id_` suffix) |
| Phase 3 — DataForSEO Standard Queue Rolling Panel (800 queries × 27 sweeps/yr) | **`~$13`** *(from `$100` DFS balance)* | **`$30`** | `$0.60` / 1,000 top-10 SERPs |
| Phase 3 — DataForSEO Backlinks Summary (unique domains, cached 90d) | **`~$36–$75`** *(from `$100` DFS balance)* | **`$105`** | `$0.024` / domain (`$100/mo` min removed Jul 2026) |
| Phase 2 & 3 — OpenRouter DeepSeek V4.1 Flash (`judge.py` + edit taxonomy) | **`$25`** | **`$50`** | `$0.09–$0.15`/1M in, `$0.18–$0.60`/1M out |
| Cloudflare R2 Compressed Archive Storage (`ranksim-archive`) | **`$0`** | **`$25`** | Free up to 10 GB/mo; `$0.015`/GB-mo after; `$0` egress |
| Reserve / Post-Core-Update Buffer | **`$0`** | **`$25`** | Only with user approval |
| **TOTAL** | **`$125` upfront** | **`$250` HARD CAP** | **Code aborts at `$250` (`$50` under `$300` ceiling)** |

---

## 7. Execution Order & Definition of Done Checklist

Execute phases strictly in order on branch `feat/category-web-and-edit-engine`. Run `pytest` after every phase and post a crisp checkpoint summary to the user.

- [ ] **Checkpoint 0 (`$0`):** Versioned schema (`store.py`), HTML hygiene/quarantine (`hygiene.py`), Common Crawl Web Graph (`cc_graph.py`), DeepSeek V4.1 Flash rates & spend ledger (`llm.py`, `ledger.py`), all unit tests passing, baseline ablation logged.
- [ ] **Checkpoint 1 (`$0`):** Category Web crawler (`category_web.py`) populated across SmartCrew + category competitors, local dense embeddings wired, interactive `/web` explorer verified in Grok Bot's browser with screenshots.
- [ ] **Account Setup (`$125` upfront):** Create & fund DataForSEO (`$100`), OpenRouter (`$25` credit cap), and Cloudflare R2 (`$0` free tier bucket `ranksim-archive`), storing credentials strictly in local `.env`.
- [ ] **Checkpoint 2 (`~$3–$10` drawn from balance):** 4-niche 800-query panel built (`data/panel_keywords.csv`), `--dry-run` verified, Historical Edit Miner finished with `>= 300–1,000+` clean verified `rs_edit_events` + matched controls, empirical "what edits worked" breakdown logged.
- [ ] **Checkpoint 3 (`~$40–$50` drawn from balance):** Day-1 + Day-7 live sweeps completed, Google noise ceiling measured (`ranksim noise`), unique domain backlinks cached, December 2026 Core Update status checked, biweekly Grok Bot schedule active.
- [ ] **Checkpoint 4:** Full ablation table (`docs/ABLATION_RESULTS.md`) + edit findings (`docs/EDIT_OUTCOME_FINDINGS.md`) published; query-grouped & niche-disjoint CV + temporal directional edit accuracy verified; `/web` and `/check` updated with live edit evidence; all `pytest` suites green; PR opened for review.
