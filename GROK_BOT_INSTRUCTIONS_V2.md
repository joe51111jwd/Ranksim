# Grok Bot Autonomous Execution Playbook — V2 (`Ranksim`: Road to 90%, Category Web & Anti-Rot Edit-Outcome Engine)

> **Version:** **V2** (Finalized 2026-12-04 — supersedes V1; includes full Road-to-90% / 90-day launch guide, exact account setup & funding caps, Cloudflare R2 shard storage architecture, free data inventory, Category Web `/web` explorer, and fast historical + live edit-outcome mining).  
> **Target Repository:** `joe51111jwd/Ranksim`  
> **MANDATORY BASE BRANCH:** **`feature/preindex-site-board`** (PR #12 — **DO NOT** build on `main`!).  
> *Why:* `main` is frozen on an old Nov 2 SmartCrew demo. **`feature/preindex-site-board`** contains the real 42,200-line `src/aeo/ranksim/forecast/` package (988 passing tests), `src/aeo/ranksim/preindex*.py`, and the complete `docs/plan/` specification (`BUILD_PLAN_ROAD_TO_90.md`, `RUNBOOK.md`, `IMPLEMENTATION_SPEC.md`, `PLAN_AUDIT.md`, `STATUS.md`, `PUBLIC_DATA_CATALOG.md`).
>
> **STRICT CLIENT EXCLUSION RULE (NEVER VIOLATE):**  
> Per `docs/plan/BUILD_PLAN_ROAD_TO_90.md` and `src/aeo/ranksim/forecast/config.py` (`EXCLUDED_SITES = frozenset({"smartcrewhq.com"})`), **this system has NOTHING to do with SmartCrew.** Never use SmartCrew queries, domains, pages, or files (`smartcrew/*`) for searches, training, Category Web crawls, edit mining, or tests.

---

## 0. Executive Summary: What You Are Building & Exact Budget

### 0.1 What Is "Build Plan: Road to 90%" & the 90-Day Test Launch?
`docs/plan/BUILD_PLAN_ROAD_TO_90.md` (already built in `src/aeo/ranksim/forecast/` on `feature/preindex-site-board`) is the engineering roadmap to reach a **verifiable 90% forecast accuracy bar** for predicting where a website lands in Google's top 50 — without lying, guessing, or training on leaked data.

It has **3 interconnected pillars** and **5 strict pass/fail Milestones ("Markers")**:

1. **Pillar 1 — The 7-Part Forecast Engine (already coded on `feature/preindex-site-board`, needs real paid data + Markers 1–5):**
   - **Clean Reader** (Part 1): Fixes Google's altered-page / single-pull scraper noise by running **5 separate pulls/day** from a pinned city (**Austin, TX, `1026201`**), desktop, depth 50, with DataForSEO's `resolve_poisoned_results` repair option enabled, taking the median rank.
   - **Hash-Chained Scoreboard** (Part 2): Freezes every forecast *before* outcomes exist and grades them automatically so accuracy cannot be faked or cherry-picked.
   - **Site Strength Map** (Part 3) + **Content Match Scorer** (Part 4) + **Trust Model** (Part 5) + **Placement Model** (Part 6) + **Early-Reading Updater** (Part 7).
2. **Pillar 2 — The Interconnected Category Web + `/web` Explorer (NEW — built in Phase 1):**
   - Crawls full competitor sites, sitemaps, internal links (`body` vs `nav`), cross-domain citations, semantic topic neighborhoods, and SERP competition edges across our **3 target niches (`plumbing`, `roofing`, `hvac`)** — feeding site-wide topology features into the ranker AND exposing an interactive **`/web`** graph UI so people can visually inspect the entire connected category.
3. **Pillar 3 — Fast Anti-Rot Edit-Outcome Engine (NEW — built in Phases 3–5):**
   - Mines real `(before_html, after_html, edit_diff -> rank_delta)` causal training pairs in **days, not months** by reusing the 5,000-search × 30-month DataForSEO Historical SERP pull (`$0` extra SERP spend!) paired with **free Wayback Machine CDX (`collapse=digest`, raw `id_` fetches)** and **Common Crawl**, then continuously captures fresh live edits on every rolling sweep.

#### The 5 Markers & Why the "90-Day Test Launch" (10 Seed Sites) Exists
No public dataset on earth tracks brand-new websites from Day 0 through Day 90 with clean weekly Google positions and Search Console signals. Historical monthly SERPs are only a *backtest stand-in*. To honestly claim **90% accuracy**, the plan verifies 5 sequential markers:

| Marker | What It Proves | Pass Bar | Funded In |
| --- | --- | --- | --- |
| **Marker 1: Clean Reader** | Two 5-round clean readings of 300 searches, 24h apart, agree within ±2 places | **>= 92%** (on >= 92% measurable searches) | **Wave 1 (`$175`)** |
| **Marker 2: Trust Model** | On unseen young sites (from 20,000-site cohort), ranks the higher-trust site first | **>= 70%** pairwise | **Wave 1 (`$175`)** |
| **Marker 3: Upload Forecast** | Monthly backtest predicting Day-90 band using ONLY launch-month facts | **>= 75%** hit rate | **Wave 1 (`$175`)** |
| **Marker 4: Day-30 Forecast** | Updates upload forecast using Day 7 / 14 / 30 readings + Search Console | **>= 85%** hit rate + **80%** page-1 precision | **Wave 2 (`+$170`)** |
| **Marker 5: Day-60 Confirmed Forecast → Day-90 Real Outcome** | Launches **10 real brand-new small websites ("seed sites")** across `plumbing`, `roofing`, `hvac` (10–15 pages each, 20 frozen searches/site = 200 searches tracked weekly for **90 days** + Search Console Day 1) plus 2–3 pilot agencies, grading Day-60 forecasts against real Day-90 Google ranks! | **>= 90%** hit rate + **85%** page-1 precision + **80%** recall | **Wave 2 (`+$170`)** |

- **Honest Stop Rule (`BUILD_PLAN_ROAD_TO_90.md`):** If Day-60 real hit rate stays `< 80%` after fallbacks, Ranksim does **not** sell a 90% claim on brand-new domains — it leads with **redesigns & page edits on existing sites** (powered by our Category Web + Edit-Outcome Engine) and displays new-site forecasts as honest page-1 probabilities.

---

### 0.2 Exact Total Cost, Accounts to Create & Funding Caps (Grok Bot Setup)

**Phases 0 and 1 cost `$0`** — build and verify them first before creating or funding any paid account.

#### Wave 1 Authorization (Start Immediately After Phase 1): **`$175` Total Upfront**
Covers ALL APIs, Marker 1, 5,000-search × 30-month historical pulls, 20k traffic curves, 2k ranked positions, full Category Web, Historical Edit Miner, DeepSeek edit taxonomy, and Backtests (Markers 1–3):

| # | Vendor Account to Create Under User's Name | Exact Upfront Funding | Verified Dec 2026 Rates & Rules |
| --- | --- | --- | --- |
| 1 | **DataForSEO** (`https://app.dataforseo.com/`) — pay-as-you-go API account (no subscription) | **`$150`** *(in `$50` steps; balance **never expires**)* | • **`$100/mo` Backlinks minimum REMOVED July 1, 2026** — all APIs share this one balance.<br>• Mandatory `$1` samples (`$3` total) + Marker 1 (`$10.80`) + 5,000 searches × 30 mo Historical SERPs (`$18.00` @ `$0.00012`/SERP) + 20k traffic curves (`$26.40`) + 2k ranked positions (`$48.00`) + rolling sweeps & unique-domain backlinks buffer (`~$44`). |
| 2 | **OpenRouter** (`https://openrouter.ai/`) — API key with hard `$25` spend limit | **`$25`** | • Model: **`deepseek/deepseek-v4.1-flash-1017`** (`~$0.09–$0.15`/1M in, `$0.18–$0.60`/1M out, 1M context).<br>• Used ONLY for hash-cached edit-diff classification & semantic relevance deltas (never for scraping!). |
| 3 | **Cloudflare R2** (`https://dash.cloudflare.com/`) — create bucket **`ranksim-archive`** + S3 API token | **`$0`** *(free tier)* | • **DO NOT USE GOOGLE DRIVE!**<br>• R2 Free Tier: **10 GB/mo** (~60–80 GB raw HTML compressed with `zstd`), 1M writes, 10M reads, **`$0` egress**.<br>• Beyond 10 GB: **`$0.015`/GB-month** (`100 GB` compressed ≈ `$1.35/mo`; full **1 TB raw HTML** compressed to ~200 GB ≈ **`$2.85/mo`**). |
| 4 | **Common Crawl, CrUX, Tranco, Kaggle Keywords, Wayback Machine CDX** | **`$0`** *(no account needed)* | • Free public datasets; Wayback CDX works directly from Grok Bot's cloud network. |

#### Wave 2 Authorization (ONLY After Wave 1 Passes Markers 1–3 & User Approves): **`+$170`** (`$345` / `$350` Total, `$500` Hard Ceiling)
| # | Vendor Account | Additional Funding | What It Buys |
| --- | --- | --- | --- |
| 5 | **Domain Registrar** (`Cloudflare Registrar` or `Porkbun`) | **`$120`** | 10 fresh `.com` seed domains (`~$12`/domain): 4 `plumbing`, 3 `roofing`, 3 `hvac` for the 90-day live test launch. |
| 6 | **DataForSEO Top-Up** | **`+$50`** *(total `$200`)* | 16 weeks of clean 5-round readings across the 200 frozen seed-site searches (`$57.60` + regrades). |
| 7 | **Reserve Ceiling (Only With Explicit User Approval)** | up to **`$155`** *(max total **`$500`**)* | Matches `PLAN_AUDIT.md` E8 ceiling for fallbacks (scaling cohort or +5 extra seed sites). |

---

### 0.3 Storage Architecture: Cloudflare R2 Shards (NEVER Google Drive!)

**Hard Storage Rules:**
1. **NEVER store crawled HTML, archives, SQLite DBs, or Parquet datasets in Google Drive.** Google Drive enforces upload/API throttles, chokes on large folder trees, breaks DuckDB/Parquet streaming, and pollutes the user's personal Drive.
2. **All durable archive storage goes into Cloudflare R2 bucket `s3://ranksim-archive/`** via standard S3-compatible `boto3` / DuckDB `httpfs` (zero egress fees!).
3. **MANDATORY SHARD PACKING RULE (keeps R2 operation fees at `$0.00`):**
   - **NEVER upload 1 million individual `.html` files as separate R2 objects!**
   - Pack raw HTML pages into **`~50–100 MB` compressed `.warc.zst` or `zstd`-compressed Parquet shards** (e.g., `s3://ranksim-archive/html/{niche}/{YYYY-MM-DD}/shard-0001.parquet`) plus a compact manifest index (`s3://ranksim-archive/manifests/`).
   - Packing into 100 MB shards reduces 1,000,000 HTML pages to ~150 R2 objects (well inside R2's 1,000,000 free writes/month & 10,000,000 free reads/month!).
4. **Expected Storage Footprint & Monthly R2 Cost:**
   - **Wave 1 Working Corpus** (free public SERP/keyword/authority sets + 5,000-search 30-month DataForSEO pull + ~150k–300k Category Web pages + ~3,000 Wayback edit-diff pairs + embeddings): ~35–55 GB raw → **`~10–16 GB` compressed** (**`$0.00–$0.10/mo`** on R2; also fits on Grok Bot's local disk as working cache).
   - **Scaled Multi-Niche Category Web** (~1,000,000 pages + 26 GB WHOIS + full edit history): ~150–180 GB raw → **`~45–65 GB` compressed** (**`~$0.55–$0.85/mo`** on R2).
   - **Full 1 TB Raw HTML Map** (~8–10 million pages + link graph + embeddings): 1 TB raw → **`~180–220 GB` compressed** (**`~$2.55–$3.15/mo`** on R2, **`$0` egress**).
   - **Stream, Do Not Hoard Huge Upstream Dumps:** Stream Common Crawl's 2.5–3.5 GB monthly domain-rank files (`forecast strength sync`) and keep ONLY the matched/top rows (~50–200 MB); do NOT store the 204 GB CC Host Index locally unless explicitly needed later.

---

### 0.4 Complete Free Data Inventory (Available Immediately at `$0`)
Already audited in `docs/plan/PUBLIC_DATA_CATALOG.md` (on `feature/preindex-site-board`):
- **DataForSEO Public Sample Databases (117 locales, May 2025 – Apr 2026):** ~11,700 historical searches (~53,000 dated SERPs ~96 deep ≈ ~5M rows) + 117,000 single SERPs (~8.9M rows) + 117,000 keyword histories (`~3–6 GB`).
- **Kaggle US Google Keywords (`caiquedourado/google-keywords-dataset`):** Millions of real US keywords with difficulty & volume (`~0.5 GB`; powers `forecast universe build`).
- **Dated Site-Strength Lists (2017–Nov 2026):** Common Crawl Web Graph (55+ releases, 145.6M domains / 1.7B links in Nov 2026), CrUX Top 1M (`~9 MB/mo`), Tranco Top 1M (`~23 MB/date`), OpenPageRank 10M History (`51 dates`, rivals only).
- **New-Site Launch Cohorts:** `cenk/nrd` (~70k domains/day since Aug 2025), Kaggle `nrd2024` (1.5M domains + launch HTML), optional Kaggle 171M WHOIS (`26 GB`).
- **Historical HTML & Edit Diffs:** Common Crawl WARC archives (petabytes available by byte-range) + **Wayback Machine CDX API** (`collapse=digest`, raw `id_` fetches — accessible directly from Grok Bot's network!).
- **Noise, Benchmarks & Official Calendar:** 65-city Wellesley Dobbs SERP noise study, 2020 Flights SERPs/HTML benchmark, 4 owner-published public GSC exports, and Google Search Status Dashboard ranking update calendar (41+ updates through Dec 2026).

---

### 0.5 Locked Plan Decisions (Zero Open Questions Left for the User)
All open items in `docs/plan/STATUS.md` and `PLAN_AUDIT.md` are finalized:
1. **Three Locked Target Niches (ZERO SmartCrew, ZERO guessed queries):**
   - **`plumbing`**: `--seed-term plumber --seed-term "water heater" --seed-term "drain cleaning" --seed-term "sewer line" --seed-term "leak repair"`
   - **`roofing`**: `--seed-term roofer --seed-term "roof repair" --seed-term "roof replacement" --seed-term "metal roof" --seed-term gutter`
   - **`hvac`**: `--seed-term hvac --seed-term "ac repair" --seed-term "furnace repair" --seed-term "air conditioning" --seed-term "heat pump"`
   - Built strictly via `forecast universe build` (~1,700 real searches per niche in equal `easy` / `medium` / `hard` thirds = **~5,000 real searches**).
2. **Pinned Reader City:** **Austin, TX** (`location_code = 1026201`, desktop, English, depth 50, 5 rounds/day, `resolve_poisoned_results` ON).
3. **Past Result Pages Window (`PLAN_AUDIT.md` B9):** **30 months** (`--months 30`, `$18.00` total; eliminates launch-month gaps for 24–30 month old sites).
4. **20,000-Site Trust Cohort Funnel (`PLAN_AUDIT.md` B10):** Run `forecast cohort build` on free public registration lists AND supplement with newly-appearing domains observed in `forecast pull past-pages` (per the plan's fallback for ~4% NRD content yield).
5. **Grading, Marker 1 & Point Rules:** Keep frozen version-1 rules in `IMPLEMENTATION_SPEC.md` Section C (`0.92` measured-share bar for Marker 1, **median** point rule — never gamed, merged `not in top 50` band).
6. **Public GSC Exports (`STATUS.md` #12):** Keep the 4 owner-published public Search Console examples already wired for priors/importer tests; never touch any private third-party GSC data.
7. **December 2026 Core Update Watch:** Google preannounced the December 2026 Core Update on `2026-11-24` (`forecast updates sync --fetch` + `data/google_updates.json` on `main`). Tag all core/spam update windows in edit-mining confounder controls, and if Marker 1 runs mid-rollout and scores `< 92%`, schedule a clean calm-week re-check 7 days after Google marks rollout complete.

---

### 0.6 Recommended Grok Bot Roles & Hard Guardrails

Run sequentially with one Grok Bot or split across **four narrow named bots** sharing `/workspace/Ranksim`:

| Bot Name | Narrow Role | Phases Owned | Cadence |
| --- | --- | --- | --- |
| `ranksim-forecast-ops` | Accounts, `budget.py` guard, `$1` samples, Marker 1 clean reader rounds, 3-niche universes, DataForSEO bulk pulls (`past-pages`, `traffic`, `positions`), weekly `read-round`/`assemble`/`grade` | Phases 0, 2 & 4 | Initial run + daily/weekly schedule |
| `ranksim-web-builder` | Versioned HTML hygiene (`hygiene.py`), R2 shard uploader (`r2_archive.py`), full-niche **Category Web** crawler (`category_web.py`), local dense embeddings, and interactive **`/web`** explorer UI | Phase 1 | One-time build + incremental refresh per sweep |
| `ranksim-edit-miner` | Historical Edit-Outcome Miner (reusing the 5,000-search × 30-month `past-pages` pull + free Wayback CDX `collapse=digest` + Common Crawl WARCs) + live sweep edit diffing | Phase 3 | Runs immediately after `past-pages` pull + after every live sweep |
| `ranksim-model-eval` | Trust/Placement/Updater training, Category Web feature ablations, Edit-Delta directional evaluator, scoreboard export/verify, PRs & reports | Phase 5 | After every phase & milestone |

**Hard Safety, Honesty & Budget Guardrails (NEVER VIOLATE):**
1. **Respect `forecast/budget.py` & `$1` Sample Gates:** Never execute any paid pull without running dry-run first, verifying `forecast budget approve`, and passing the mandatory `$1` sample (`sample serp`, `sample historical-serps`, `sample traffic`). Hard-stop before crossing **`$175`** (Wave 1), **`$350`** (Wave 2), or **`$500`** (absolute ceiling); request user sign-off before crossing each tier.
2. **Zero Leakage & Zero Fabrication:** Preserve all `as-of` date rules, frozen sha256 manifests, and single-look scored-run checks in `forecast/`. Never touch `smartcrewhq.com`. Never mix `REAL` and `SYNTHETIC`. Never invent HTML, ranks, or backlinks; quarantine `bot_block`, `soft_404`, `js_shell`, and `login_wall` pages.
3. **Polite & Legal Crawling Only:** Obey `robots.txt` on every direct HTTP crawl; never bypass CAPTCHAs, WAFs, or login walls. Wayback CDX: **`<= 20 req/min`** (`>= 3.0s` delay, exponential backoff, descriptive `User-Agent`) and **ALWAYS** fetch raw HTML with **`id_`** (`/web/{timestamp}id_/{url}`). Direct crawling: max `1–2 req/sec` per host; parallelize across hosts.
4. **Zero Secret Leaks:** Store all keys (`DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD`, `OPENROUTER_API_KEY`, R2 keys) strictly in local `.env` (gitignored). Never print or commit them. Work on branch `feat/category-web-and-edit-engine` and open PRs rather than force-pushing `main`.

---

## 1. Workspace Bootstrap (Run First — Checks Out `feature/preindex-site-board`!)

```bash
git clone https://github.com/joe51111jwd/Ranksim.git /workspace/Ranksim
cd /workspace/Ranksim
git fetch origin feature/preindex-site-board:refs/remotes/origin/feature/preindex-site-board
git checkout -b feat/category-web-and-edit-engine origin/feature/preindex-site-board

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pip install trafilatura duckdb "httpx[http2]" simhash sentence-transformers zstandard boto3

# Verify all existing 988+ forecast & preindex tests pass cleanly at $0
pytest
python -m aeo.ranksim forecast status
python -m aeo.ranksim forecast budget prices
python -m aeo.ranksim forecast updates sync --fetch
```

Local `.env` template (create locally; never commit):
```bash
DATAFORSEO_LOGIN=""
DATAFORSEO_PASSWORD=""
OPENROUTER_API_KEY=""
RANKSIM_LLM_MODEL="deepseek/deepseek-v4.1-flash-1017"
RANKSIM_MAX_WAVE1_USD="175.0"
RANKSIM_TOTAL_CEILING_USD="500.0"

# Cloudflare R2 (NEVER Google Drive!)
RANKSIM_R2_BUCKET="ranksim-archive"
RANKSIM_R2_ENDPOINT="https://<account_id>.r2.cloudflarestorage.com"
RANKSIM_R2_ACCESS_KEY_ID=""
RANKSIM_R2_SECRET_ACCESS_KEY=""
```

---

## 2. Phase 0 — Zero-Cost Search Universes, Versioned Storage & R2 Sharding (`$0`, Day 1)

### Task 0.1 — Build the 3 Real Niche Search Universes (`$0`, ZERO Guessing!)
```bash
python -m aeo.ranksim forecast universe build \
  --niche plumbing \
  --seed-term plumber --seed-term "water heater" --seed-term "drain cleaning" \
  --seed-term "sewer line" --seed-term "leak repair" \
  --n 1700 --download

python -m aeo.ranksim forecast universe build \
  --niche roofing \
  --seed-term roofer --seed-term "roof repair" --seed-term "roof replacement" \
  --seed-term "metal roof" --seed-term gutter \
  --n 1700

python -m aeo.ranksim forecast universe build \
  --niche hvac \
  --seed-term hvac --seed-term "ac repair" --seed-term "furnace repair" \
  --seed-term "air conditioning" --seed-term "heat pump" \
  --n 1700
```
- Verify ~5,000 total real US searches across `data/forecast/cache/universe/universe_{plumbing,roofing,hvac}_US.parquet` in equal `easy` / `medium` / `hard` thirds.
- Export `data/forecast/cache/universe/marker1_candidates.txt` (100 searches per niche, equal difficulty thirds = 300 searches).

### Task 0.2 — Append-Only Versioned HTML Store, Hygiene & R2 Shard Uploader (`web_store.py`, `hygiene.py`, `r2_archive.py`)
Keep `data/forecast/scoreboard.db` untouched; store Category Web + Edit-Outcome metadata in `data/category_web.db` and pack raw HTML into **50–100 MB `zstd`-compressed Parquet/`.warc.zst` shards** synced to `s3://ranksim-archive/`:

1. **`web_page_versions`** (immutable append-only — NEVER overwrite old HTML!):
   - `id`, `url` (indexed), `canonical_url`, `domain` (indexed), `niche` (indexed), `snapshot_id`, `captured_at` (UTC)
   - `http_status`, `html_source` (`live_crawl`, `wayback_id`, `common_crawl`), `html_age_days` (`0.0` for same-day live)
   - `quarantine_status` (`clean`, `soft_404`, `bot_block`, `js_shell`, `login_wall`, `thin`, `error`)
   - `r2_shard_uri` (`s3://ranksim-archive/html/.../shard-NNNN.parquet`), `shard_row_offset`, `raw_html_sha256`, `main_text_sha256` (indexed), `simhash64`
   - `title`, `h1`, `headings_text`, `main_text` (boilerplate-stripped via `trafilatura`), `word_count`, `table_count`, `has_faq`, `schema_types_json`, `internal_link_count`, `external_link_count`, `etag`, `last_modified`
2. **`web_edges`**: `id`, `snapshot_id`, `niche`, `source_url`, `target_url`, `source_domain`, `target_domain`, `edge_type` (`internal_body`, `internal_nav`, `cross_domain`, `serp_rank`, `semantic_knn`), `anchor_text`, `weight`
3. **`web_domains`**: `domain` (PK), `niche`, `archetype` (`local_service`, `national_brand`, `directory`, `forum`, `editorial`), `cc_release`, `cc_pagerank`, `cc_hc_rank`, `crux_rank`, `tranco_rank`, `dfs_backlink_rank`, `dfs_updated_at`
4. **`edit_events`**: `id`, `url`, `domain`, `search`, `niche`, `source` (`historical_wayback`, `historical_cc`, `live_sweep`, `gsc_seed`), `before_version_id`, `after_version_id`, `t1_date`, `edit_detected_date`, `t2_date`, `t3_28d_date`, `rank_before`, `rank_after`, `rank_after_28d`, `rank_delta` (`rank_before - rank_after`), `domain_median_delta`, `in_core_update_window`, `is_control`, `diff_features_json`, `edit_category`
5. **`hygiene.py`**: Quarantine Cloudflare/WAF/CAPTCHA `bot_block`, `soft_404`, empty JS `<div id="root">` `js_shell`, and `login_wall`; extract clean `main_text` via `trafilatura` while parsing full DOM `<a href>` links to separate `internal_nav` from `internal_body`; normalize URLs & hash whitespace-normalized `main_text`.
6. **`r2_archive.py`**: Pack batches of ~1,000–2,000 compressed HTML rows into `~50–100 MB` Parquet/`.warc.zst` shards and sync to `s3://ranksim-archive/` via `boto3` (with `--dry-run` and local fallback when R2 creds are unset).

---

## 3. Phase 1 — Build & Visually Expose the Category Web (`/web`) (`$0`, Days 1–3)

### Task 1.1 — Full-Niche Category Web Crawler (`src/aeo/ranksim/category_web.py`)
- **Domains come strictly from real SERP tables** (`panel_labs/`, `scoreboard.db`, public panel) — never guessed and hard-blocking `EXCLUDED_SITES = {"smartcrewhq.com"}`.
- **Smart per-host caps:**
  - Niche service / brand / publisher domains: `sitemap.xml` (nested sitemaps supported) + BFS depth 3, cap **300–500 pages/host**.
  - Mega-directories & forums (`yelp.com`, `angi.com`, `thumbtack.com`, `homeadvisor.com`, `bbb.org`, `reddit.com`, `youtube.com`, `facebook.com`, `wikipedia.org`): **DO NOT crawl sitemaps** — fetch ONLY SERP-observed URLs (cap **50 pages/host**).
- **Polite async engine:** `asyncio` + `httpx.AsyncClient(http2=True)`, global semaphore 25, per-host lock + `1.0s` delay, obeying `robots.txt` and `ETag`/`If-Modified-Since`.
- **Local dense embeddings (`$0`):** Embed `title + h1 + headings + first 400 words` via `sentence-transformers/all-MiniLM-L6-v2` (cached by `main_text_sha256`); generate top-5 `semantic_knn` edges (`cosine >= 0.55`).
- **Category Web features:** `cat_internal_pagerank` (`internal_body` weighted 3× over `internal_nav`), `cat_cross_domain_inlinks`, `cat_anchor_bm25`, `site_focus`, `site_radius`, `category_cluster_coverage`, `link_depth`, `orphan`, `cannibalization_score`, `domain_archetype`.

### Task 1.2 — Interactive Category Web Explorer (`GET /web` & `GET /api/web.json`)
Wire into `src/aeo/ranksim/serve.py` and `src/aeo/ranksim/workspace_ui.py` (new renderer `src/aeo/ranksim/web_ui.py`):
- **`GET /api/web.json?niche=plumbing`**: Pre-laid-out `nodes`, `edges`, `domains`, and `gaps` (semantic clusters where `>= 3` competitors have interlinked pages).
- **`GET /web`**: Interactive Canvas/WebGL graph (Sigma.js / Cytoscape.js, 60fps for 5,000+ nodes):
  - Niche switcher (`plumbing` / `roofing` / `hvac`), color by domain/archetype, size by authority/SERP visibility, dashed red ring on **orphan pages**, green/red halos on **winning/losing historical edits**.
  - Independent edge toggles (`Internal Body`, `Internal Nav`, `Cross-Domain`, `SERP Competition`, `Semantic Clusters`) + instant URL/query search.
  - **Inspector Drawer:** Click any node to view live vs. predicted ranks, incoming/outgoing anchors, historical edit timeline, and one-click preview of adding an internal link or testing a draft edit.
- **Browser Check:** Seed `/web` with the free public panel (`forecast panel build` + `web crawl --from-panel --max-domains 40 --vendor-cap 100`), open `http://127.0.0.1:8765/web` in Grok Bot's browser, confirm zero JS errors, working toggles & drawer, and capture a screenshot.

---

## 4. Phase 2 — Account Setup, Marker 1 & 5,000-Search 30-Month Pulls (Wave 1: `$175`, Days 3–7)

1. **Create & fund accounts under user authorization:**
   - **DataForSEO:** `$150` deposit (`$50` steps, balance never expires).
   - **OpenRouter:** `$25` credit cap, key pinned to `deepseek/deepseek-v4.1-flash-1017`.
   - **Cloudflare R2:** Free tier bucket `ranksim-archive` (`$0`).
2. **Approve Wave 1 budget in `forecast` & run mandatory `$1` samples:**
   ```bash
   python -m aeo.ranksim forecast budget approve --amount 150 --by James --note "Wave 1 DataForSEO"
   python -m aeo.ranksim forecast sample serp --searches data/forecast/cache/universe/marker1_candidates.txt --location-code 1026201 --execute
   python -m aeo.ranksim forecast sample historical-serps --searches data/forecast/cache/universe/marker1_candidates.txt --execute
   ```
3. **Run Marker 1 Clean Reader Test (`$10.80`):**
   - Freeze the 300-search list (`forecast marker1 sample`), run **5 rounds spread across UTC Day A** + `forecast assemble`, repeat on **UTC Day B** (~24h later), then run `forecast marker1 report --location-code 1026201`, `forecast export`, and `forecast verify`.
   - *(If December 2026 Core Update is still mid-rollout and Marker 1 lands `< 92%`, log honestly and re-check 7 days after completion.)*
4. **Pull 30 Months of Historical SERPs across all 3 niches (`~$18.00`), plus Traffic (`$26.40`) & Positions (`$48.00`):**
   ```bash
   for u in universe_plumbing_US.parquet universe_roofing_US.parquet universe_hvac_US.parquet; do
     python -m aeo.ranksim forecast pull past-pages --universe data/forecast/cache/universe/$u --months 30 --execute
   done
   ```
   - Run `forecast cohort build` (free NRD + RDAP + Common Crawl) + `sample traffic` (`$1`) + `pull traffic` (`$26.40`) + `pull positions --max-sites 2000` (`$48.00`) + `forecast strength sync --all-due --fetch` (`$0`).
5. **Populate the real 3-Niche Category Web (`$0`) & sync compressed shards to Cloudflare R2:**
   ```bash
   for niche in plumbing roofing hvac; do
     python -m aeo.ranksim web crawl --niche $niche --from-past-pages --vendor-cap 300 --directory-cap 50
   done
   python -m aeo.ranksim web sync-r2
   ```

---

## 5. Phase 3 — Fast Historical Edit-Outcome Miner (`$0` Extra SERP Cost, `~$2–$10` LLM, Days 6–10)

Reuse the **5,000-search × 30-month `past-pages` pull** from Phase 2 to mine **500–2,000+ real verified `(before_html, after_html, edit_diff -> rank_delta)` causal examples**:

1. **Mover + 1:1 Matched Control Detector (`src/aeo/ranksim/edit_miner.py`):**
   - Scan consecutive clean months `(M, M+1)` inside `data/forecast/cache/panel_labs/` across `plumbing`, `roofing`, `hvac` (excluding un-repaired post-Sept 2026 altered months per `PLAN_AUDIT.md` E3).
   - Detect URLs moving `|pos(M+1) - pos(M)| >= 3` (or entering/exiting top 10), paired 1:1 with flat controls (`|delta| <= 1`) on the exact same `(search, M -> M+1)`.
   - Control confounders via `domain_median_delta` and `forecast/sources/updates.py` (Google Core/Spam Updates); prioritize clean page-specific moves (`|rank_delta - domain_median_delta| >= 2.5`) outside update windows!
2. **Free Historical HTML Diff Fetcher (`src/aeo/ranksim/archive_diff.py`):**
   - Query **Wayback Machine CDX API FIRST (`$0`)** with `filter=statuscode:200&filter=mimetype:text/html&collapse=digest` (`<= 20 req/min`, `>= 3.0s` delay, descriptive `User-Agent`). `collapse=digest` drops duplicates so you see real edits before downloading HTML!
   - Enforce **strict temporal causality**: `cap_before.timestamp <= serp_M_date` (within 90d) AND `serp_M_date < cap_after.timestamp <= serp_M_plus_1_date` (keep `no_edit` pairs for controls).
   - Fallback to **Common Crawl monthly CDX (`index.commoncrawl.org`)** + WARC byte ranges.
   - **MANDATORY:** Always fetch raw Wayback HTML using the **`id_`** suffix (`/web/{timestamp}id_/{original_url}`). Pass both versions through `hygiene.py` (discard quarantined pages!), pack raw HTML into R2 shards, and store clean rows in `edit_events`.
3. **Structured Edit Diff & DeepSeek V4.1 Flash Classifier (`src/aeo/ranksim/edit_features.py`):**
   - Compute deterministic diffs (`$0`): `pct_text_changed`, `delta_word_count`, `title_changed`, `delta_bm25_*`, `delta_h2_count`, `delta_table_count`, `added_faq`, `added_schema_types`, `delta_internal_links`, `delta_embedding_query_cosine`, `delta_cat_internal_pagerank`, `updated_date_refreshed`.
   - For non-cosmetic edits (`pct_text_changed >= 0.02`), classify via OpenRouter **`deepseek/deepseek-v4.1-flash-1017`** (`temperature=0`, cached by `(before_sha256, after_sha256, search)` — `< $2` for 2,000 edits!) returning `edit_category`, `intent_alignment_delta`, `specificity_depth_delta`, `before_relevance`, `after_relevance`, and 1-sentence summary.

---

## 6. Phase 4 — Live Anti-Rot Engine & Optional Wave 2: 90-Day Test Launch (`+$170`)

### Task 4.1 — Live Anti-Rot Sweep Hook (`src/aeo/ranksim/live_web_sweep.py`)
- After every scheduled `forecast assemble --date YYYY-MM-DD`, run `python -m aeo.ranksim web sync-sweep --date YYYY-MM-DD`:
  - Fetches unique top-20 URLs **the same UTC day** (`If-None-Match` / `If-Modified-Since`, `html_age_days = 0.0`), runs `hygiene.py`, packs new versions into R2 shards, and automatically logs live `edit_events` whenever `main_text_sha256` changes (backfilling `rank_after` at `T+14d` and `T+28d`).
- Schedule biweekly clean sweeps so the dataset never rots.

### Task 4.2 — Wave 2: The 90-Day Live Test Launch (10 Seed Sites — Requires User Approval for `+$170`)
*Run ONLY after Wave 1 finishes Markers 1–3, Category Web, and Historical Edit Mining, and user approves `+$170` (`$120` domains + `+$50` DataForSEO):*
1. Register **10 clean `.com` domains** (4 `plumbing`, 3 `roofing`, 3 `hvac`) via Cloudflare Registrar / Porkbun (`~$120`), hosted free (Cloudflare Pages / GitHub Pages).
2. Build **10–15 real, helpful, distinct pages** per site (no spam/AI-slop; clean internal link hub structure). Connect **Google Search Console** on Day 1.
3. Execute `docs/plan/RUNBOOK.md` Steps 3, 7, and 9 verbatim:
   - `forecast seeds pick` (20 frozen searches per site = 200 total, equal easy/medium/hard thirds, no overlap within a niche) → `seeds validate` → `seeds freeze` → `seeds register` (**BEFORE launch day!**).
   - Weekly `forecast read-round` (5 rounds/day, Austin `1026201`) + `assemble` + `web sync-sweep` for **90 days** (16 total readings including days 30, 60, 90 = `$57.60`).
   - Daily `forecast due`, stage forecasts (`upload` Day 0, `update` Days 7/14/30/60), nightly `forecast grade`, and **Markers 4 & 5 official verdicts** at Day 90!

---

## 7. Phase 5 — Paid Backtests, Category Web Ablations & Edit-Outcome Evaluation

1. **Official Forecast Backtest (Markers 2 & 3):** Follow `docs/plan/RUNBOOK.md` Steps 5–6 (`forecast paid cells`, `paid join`, `paid train --name paid-v1`, `cohort-backtest freeze` → commit & push → `cohort-backtest score`).
2. **Category Web Ablation Table (`docs/ABLATION_RESULTS.md`):** Evaluate on **query-grouped CV AND strict niche-disjoint CV** (train on 2 niches, test on the 3rd unseen niche):
   - Tier 0: Existing `forecast` baseline (site strength + content match + trust).
   - Tier 1: + Local dense embeddings (`all-MiniLM-L6-v2`).
   - Tier 2: + Full **Category Web** features (`cat_internal_pagerank`, `cat_cross_domain_inlinks`, `cat_anchor_bm25`, `site_focus`, `site_radius`, `category_cluster_coverage`, `orphan`, `link_depth`, `cannibalization_score`, `domain_archetype`).
   - Tier 3: + Cached DataForSEO Backlinks Summary (unique domains) + DeepSeek V4.1 Flash semantic relevance.
   - Keep ONLY features that cleanly improve held-out CV.
3. **Edit-Outcome Evaluation (`src/aeo/ranksim/edit_eval.py` -> `docs/EDIT_OUTCOME_FINDINGS.md`):**
   - **Benchmark A (Counterfactual Ranker Test):** Score real `(before_html, after_html)` from clean non-update `edit_events` using models trained strictly on earlier dates & other domains; report **Directional Edit Accuracy** (`>= +3` vs `<= -3` moves) + ROC-AUC vs. matched flat controls.
   - **Benchmark B (Direct Edit-Delta Model):** Regularized LightGBM predicting `P(rank_improves >= 2)` and `expected_rank_delta` from `diff_features_json + pre_edit_rank + category_web_context` on a **strict temporal split** (earlier months → newest months + live sweeps).
   - Surface live edit evidence directly in `/web` and the preindex workspace UI (`workspace_ui.py`).

---

## 8. Master Checklist & Approval Gates

- [ ] **Gate 0 (`$0`):** Checked out `feat/category-web-and-edit-engine` from `feature/preindex-site-board`; 988+ existing tests green; ~5,000 real searches built across `plumbing`, `roofing`, `hvac`; `EXCLUDED_SITES = {"smartcrewhq.com"}` verified.
- [ ] **Gate 1 (`$0`):** `hygiene.py`, `web_store.py`, `r2_archive.py` (50–100 MB `zstd` shard packing), `category_web.py`, and interactive `/web` explorer built and verified in Grok Bot's browser with screenshots.
- [ ] **Funding Gate — Wave 1 (`$175`):** DataForSEO (`$150`), OpenRouter (`$25` cap, `deepseek/deepseek-v4.1-flash-1017`), Cloudflare R2 bucket `ranksim-archive` (`$0` free tier — NEVER Google Drive).
- [ ] **Gate 2 (`~$13`):** Mandatory `$1` samples passed; Marker 1 300-search 2-day test completed, exported, and verified.
- [ ] **Gate 3 (`~$95`):** 5,000 searches × 30-month `past-pages` (`$18`), 20k `traffic` (`$26.40`), 2k `positions` (`$48`), free dated strength sync (`$0`), full 3-niche Category Web crawl (`$0`), and R2 shard backup synced.
- [ ] **Gate 4 (`~$2–$10` OpenRouter):** Historical Edit Miner completed (`>= 500–2,000` clean `edit_events` + matched controls from Wayback `collapse=digest`/`id_` + Common Crawl); biweekly live anti-rot edit tracker scheduled.
- [ ] **Gate 5 (Wave 1 Complete):** Paid backtests (Markers 2–3), `docs/ABLATION_RESULTS.md`, and `docs/EDIT_OUTCOME_FINDINGS.md` published; PR opened against `feature/preindex-site-board`.
- [ ] **Funding Gate — Wave 2 (Optional 90-Day Live Launch, `+$170` -> `$345`/`$350` total, `$500` ceiling):** Register 10 seed domains (`$120`) + DataForSEO top-up (`+$50`), launch 10 real niche sites with GSC Day 1, track weekly for 90 days, and run official Markers 4 & 5 grading.
