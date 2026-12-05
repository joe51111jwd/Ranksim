# Grok Bot Autonomous Execution Playbook: `Ranksim` Forecast Engine, Category Web & Anti-Rot Edit-Outcome Pipeline

> **Target Repository:** `joe51111jwd/Ranksim`  
> **MANDATORY BASE BRANCH:** **`feature/preindex-site-board`** (PR #12, NOT `main`!).  
> *Why:* `main` is frozen on the legacy Nov 2 SmartCrew demo. **`feature/preindex-site-board`** holds the entire 42,200-line `src/aeo/ranksim/forecast/` system (988 passing tests), `src/aeo/ranksim/preindex*.py`, and the official build plan (`docs/plan/BUILD_PLAN_ROAD_TO_90.md`, `RUNBOOK.md`, `IMPLEMENTATION_SPEC.md`, `PLAN_AUDIT.md`, `STATUS.md`, `PUBLIC_DATA_CATALOG.md`).
>
> **STRICT CLIENT EXCLUSION RULE (NEVER VIOLATE):**  
> Per `docs/plan/BUILD_PLAN_ROAD_TO_90.md` and `src/aeo/ranksim/forecast/config.py` (`EXCLUDED_SITES = frozenset({"smartcrewhq.com"})`), **this system has NOTHING to do with SmartCrew.** Never use SmartCrew queries, domains, pages, or files (`smartcrew/*`) for training, search targeting, Category Web crawls, edit mining, or testing.
>
> **APPROVED SPEND AUTHORIZATION:**
> - **Wave 1 (APIs + Category Web + Marker 1 + 5,000-Search Historical Pulls + Edit Miner + Backtests): `$175` upfront** (`$150` DataForSEO + `$25` OpenRouter + `$0` Cloudflare R2 free tier).
> - **Full Road-to-90% Plan (adds 10 Seed-Site Domains + 16 Weeks of Clean Readings for Markers 4–5): `$350` total upfront** (`$200` DataForSEO + `$25` OpenRouter + `$120` for 10 domains + `$0` R2), with a **`$500` hard ceiling** (matching `docs/plan/PLAN_AUDIT.md` E8).
> - **Phases 0 & 1 cost `$0`** — do not spend a cent until Phase 1 is built and verified.

---

## 0. Finalized Decisions, Accounts to Create & Hard Guardrails

### 0.1 Locked Plan Decisions (Resolving All Open Items in `docs/plan/STATUS.md` & `PLAN_AUDIT.md`)
All open decisions from `docs/plan/STATUS.md` and `PLAN_AUDIT.md` are **resolved and locked** so Grok Bot can execute autonomously without blocking:

1. **Three Target Agency Niches (ZERO SmartCrew, ZERO guessed queries):**
   - **`plumbing`** — `--seed-term plumber --seed-term "water heater" --seed-term "drain cleaning" --seed-term "sewer line" --seed-term "leak repair"`
   - **`roofing`** — `--seed-term roofer --seed-term "roof repair" --seed-term "roof replacement" --seed-term "metal roof" --seed-term gutter`
   - **`hvac`** — `--seed-term hvac --seed-term "ac repair" --seed-term "furnace repair" --seed-term "air conditioning" --seed-term "heat pump"`
   - *How searches are built:* Strictly via the repo's built-in `python -m aeo.ranksim forecast universe build` (pulling real US Google keywords from Kaggle `caiquedourado/google-keywords-dataset` + DataForSEO keyword samples, filtered by frozen `UniverseRule`, stratified into **equal `easy` / `medium` / `hard` difficulty terciles** — ~1,667 searches per niche = **5,000 real searches total**).
2. **Pinned Reader City:** **Austin, TX** (`location_code = 1026201`, desktop, English, depth 50, 5 rounds/day, `resolve_poisoned_results` ON).
3. **Past Result Pages Window (`PLAN_AUDIT.md` B9):** **30 months** (`--months 30`, `$18.00` instead of `$14.40`, eliminates launch-month gaps for sites 24–30 months old).
4. **20,000-Site Trust Cohort Funnel (`PLAN_AUDIT.md` B10):** Run `forecast cohort build` on free public registration lists AND supplement with newly-appearing domains discovered directly from `forecast pull past-pages` (per the plan's own fallback when raw NRD content yield is ~4%).
5. **Grading Rule, Marker 1 Rule, and Point Rule:** Keep the frozen version-1 rules in `docs/plan/IMPLEMENTATION_SPEC.md` Section C (`0.92` measured-share bar for Marker 1, **median** point rule — never gamed, merged `not in top 50` band).
6. **Public GSC Examples (`STATUS.md` #12):** Keep the 4 owner-published public Search Console examples already wired for priors/importer tests; never touch any company's private Search Console.
7. **Repo Visibility:** Make `joe51111jwd/Ranksim` private (user action or confirm before uploading any client/pilot data).
8. **December 2026 Core Update Watch:** Google preannounced the December 2026 Core Update on `2026-11-24` (recorded in `data/google_updates.json` on `main` and refreshed via `python -m aeo.ranksim forecast updates sync --fetch`). Tag core/spam update windows in all edit-mining confounder controls, and if Marker 1 lands during active rollout turbulence, follow the plan's rule: re-verify Marker 1 in a calm week after Google marks completion.

### 0.2 Exact Vendor Accounts & Funding Authorization (Create Before Phase 2)
*Phases 0 and 1 cost **`$0`** and require no paid accounts.*

| # | Vendor | Account Action | Wave 1 Deposit | Full Plan Deposit | Verified Dec 2026 Pricing & Terms |
| --- | --- | --- | --- | --- | --- |
| 1 | **DataForSEO** (`https://app.dataforseo.com/`) | Create pay-as-you-go API account (no subscription) | **`$150`** | **`$200`** *(in `$50` steps)* | • Balance **never expires**.<br>• **`$100/mo` Backlinks commitment REMOVED July 1, 2026** — Standard Queue SERPs (`$0.60`/1k, `$0.018` per 5-pull repaired clean reading), Labs Historical SERPs (`$0.00012`/SERP), Historical Bulk Traffic (`$26.40`/20k sites), Ranked Keywords (`$48`/2k sites), and Backlinks Summary (`$0.024`/domain) all share this one balance. |
| 2 | **OpenRouter** (`https://openrouter.ai/`) | Create account, generate key with `$25` spend limit | **`$25`** | **`$25`** | • Model: **`deepseek/deepseek-v4.1-flash-1017`** (`~$0.09–$0.15`/1M in, `$0.18–$0.60`/1M out, 1M context).<br>• Used ONLY for hash-cached edit-diff classification & semantic relevance deltas (never for scraping!). |
| 3 | **Cloudflare R2** (`https://dash.cloudflare.com/`) | Create bucket `ranksim-archive` + S3 API token | **`$0`** | **`$0`** | • **Free tier:** 10 GB/mo (`~60–80 GB` raw HTML compressed with `zstd`), 1M writes, 10M reads, **`$0` egress**.<br>• Beyond 10 GB: `$0.015`/GB-mo (`100 GB` compressed ≈ `$1.35/mo`). |
| 4 | **Domain Registrar** *(Cloudflare Registrar / Porkbun — Wave 2 only)* | Register 10 clean niche domains (3–4 per niche: `plumbing`, `roofing`, `hvac`) | **`$0`** *(deferred to Wave 2)* | **`$120`** (`~$12`/domain) | • Only needed when launching the 10 seed sites for Markers 4 & 5 (`forecast seeds pick / freeze / register`). |
| 5 | **Common Crawl, CrUX, Tranco, Kaggle Keywords, Wayback CDX** | No paid account required | **`$0`** | **`$0`** | • Open public datasets; Wayback CDX works directly from Grok Bot's cloud network. |

### 0.3 Recommended Grok Bot Roles (Shared Cloud Computer)
Run sequentially with one Grok Bot or split across **four narrow named bots** sharing `/workspace/Ranksim`:

| Bot Name | Narrow Role | Phases Owned | Cadence |
| --- | --- | --- | --- |
| `ranksim-forecast-ops` | Budget guard, `$1` samples, Marker 1 clean reader rounds, 3-niche universe build, DataForSEO bulk pulls (`past-pages`, `traffic`, `positions`), weekly scheduled `read-round` + `assemble` + `grade` | Phases 0, 2 & 4 | Initial run + daily/weekly schedule |
| `ranksim-web-builder` | Versioned HTML hygiene (`hygiene.py`), full-niche **Category Web** crawler (`category_web.py`), local dense embeddings, and interactive **`/web`** explorer UI | Phase 1 | One-time build + incremental refresh per sweep |
| `ranksim-edit-miner` | Historical Edit-Outcome Miner (reusing the 5,000-search × 30-month `past-pages` pull + free Wayback CDX `collapse=digest` + Common Crawl WARCs) + live sweep edit diffing | Phase 3 | Runs immediately after `past-pages` pull + after every live sweep |
| `ranksim-model-eval` | Trust/Placement/Updater training, Category Web feature ablations, Edit-Delta directional evaluator, scoreboard export/verify, PRs & reports | Phase 5 | After every phase & milestone |

### 0.4 Hard Safety, Honesty & Budget Guardrails (NEVER VIOLATE)
1. **Respect `forecast/budget.py` Spend Guard:**
   - Every DataForSEO call MUST pass through `forecast budget approve` AND the mandatory **`$1` sample gate** (`forecast sample serp`, `forecast sample historical-serps`, `forecast sample traffic`) before any bulk pull!
   - Always run without `--execute` (dry run) first, verify exact USD cost, and enforce hard ceiling `$350` upfront / `$500` total.
   - Pause and confirm with the user before crossing `$175`, `$350`, or `$500`, and before pushing directly to `main` (work on a clean branch off `feature/preindex-site-board`: `feat/category-web-and-edit-engine`).
2. **Never Leak Future Data (`as-of` Discipline) & Never Fabricate:**
   - Preserve every `as-of` date check, frozen manifest sha256 check, and scored-run check in `src/aeo/ranksim/forecast/`.
   - Never train or score on `smartcrewhq.com`. Never mix `REAL` and `SYNTHETIC` tables.
   - Never invent HTML, ranks, or backlink scores for blocked/missing URLs; quarantine garbage fetches (`bot_block`, `soft_404`, `js_shell`, `login_wall`).
3. **Polite & Legal Crawling Only:**
   - Respect `robots.txt` on every direct HTTP crawl; never bypass CAPTCHAs, WAFs, or login walls.
   - Wayback Machine CDX API: **max 20 requests/minute** (`>= 3.0s` delay, exponential backoff on `429`/`503`, descriptive `User-Agent`), and **ALWAYS** fetch raw HTML with the `id_` suffix (`/web/{timestamp}id_/{url}`) so Wayback does not inject its toolbar.
   - Direct niche site crawling: max `1–2 req/sec` per host; parallelize **across** different hosts.
4. **Zero Secret Leaks:**
   - Keep `DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD`, `OPENROUTER_API_KEY`, and R2 keys strictly in local `.env` (gitignored). Never print or commit them.

### 0.5 Workspace Bootstrap (Run First — Checks Out `feature/preindex-site-board`!)
```bash
git clone https://github.com/joe51111jwd/Ranksim.git /workspace/Ranksim
cd /workspace/Ranksim
git fetch origin feature/preindex-site-board:refs/remotes/origin/feature/preindex-site-board
git checkout -b feat/category-web-and-edit-engine origin/feature/preindex-site-board

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pip install trafilatura duckdb "httpx[http2]" simhash sentence-transformers zstandard boto3

# Verify the existing 988+ forecast & preindex tests pass cleanly with $0 spent
pytest
python -m aeo.ranksim forecast status
python -m aeo.ranksim forecast budget prices
python -m aeo.ranksim forecast updates sync --fetch
```

---

## 1. Phase 0 — Zero-Cost Search Universes, Strength Lists & Anti-Rot Storage (`$0`, Day 1)

**Objective:** Build the **real 5,000-search target universes** across `plumbing`, `roofing`, and `hvac` using the repo's built-in `forecast universe build`, sync the free dated authority lists, and add the append-only versioned HTML + Category Web + Edit-Event schema without breaking any existing forecast/preindex test.

### Task 0.1 — Build the 3 Real Niche Search Universes (`$0`, ZERO Guessing!)
Use the repo's existing `forecast/sources/universe.py` (pulls real US keywords from Kaggle `caiquedourado/google-keywords-dataset` + DataForSEO public samples, filters out big brands & navigational junk via frozen `UniverseRule`, stratifies into equal `easy` / `medium` / `hard` terciles):

```bash
# 1) Plumbing (~1,700 searches in equal easy/medium/hard thirds)
python -m aeo.ranksim forecast universe build \
  --niche plumbing \
  --seed-term plumber --seed-term "water heater" --seed-term "drain cleaning" \
  --seed-term "sewer line" --seed-term "leak repair" \
  --n 1700 --download

# 2) Roofing (~1,700 searches in equal easy/medium/hard thirds)
python -m aeo.ranksim forecast universe build \
  --niche roofing \
  --seed-term roofer --seed-term "roof repair" --seed-term "roof replacement" \
  --seed-term "metal roof" --seed-term gutter \
  --n 1700

# 3) HVAC (~1,700 searches in equal easy/medium/hard thirds)
python -m aeo.ranksim forecast universe build \
  --niche hvac \
  --seed-term hvac --seed-term "ac repair" --seed-term "furnace repair" \
  --seed-term "air conditioning" --seed-term "heat pump" \
  --n 1700
```
- Verify output files exist under `data/forecast/cache/universe/` (`universe_plumbing_US.parquet`, `universe_roofing_US.parquet`, `universe_hvac_US.parquet`), print total counts per difficulty tercile, and confirm `smartcrewhq.com` / construction SaaS terms are absent.
- Build a combined `data/forecast/cache/universe/marker1_candidates.txt` (100 searches from each of the 3 niches, equal easy/medium/hard thirds = 300 searches) for Marker 1!

### Task 0.2 — Add Versioned HTML Hygiene, Category Web & Edit-Event Tables (`src/aeo/ranksim/web_store.py`, `hygiene.py`)
Keep `data/forecast/scoreboard.db` untouched so all hash chains and 988 tests stay green; store the Category Web & Edit-Outcome corpus in a dedicated SQLite/DuckDB database (`data/category_web.db`, backed up compressed to R2):

1. **`web_page_versions`** (append-only, NEVER overwrite old HTML!):
   - `id`, `url` (indexed), `canonical_url`, `domain` (indexed), `niche` (indexed), `snapshot_id`
   - `captured_at` (UTC, indexed), `http_status`, `html_source` (`live_crawl`, `wayback_id`, `common_crawl`)
   - `html_age_days` (`0.0` for same-day live fetches), `quarantine_status` (`clean`, `soft_404`, `bot_block`, `js_shell`, `login_wall`, `thin`, `error`)
   - `raw_html_zstd` (blob or R2 `storage_uri`), `raw_html_sha256`, `main_text_sha256` (indexed), `simhash64`
   - `title`, `h1`, `headings_text`, `main_text` (boilerplate-stripped via `trafilatura`), `word_count`, `table_count`, `has_faq`, `schema_types_json`, `internal_link_count`, `external_link_count`, `etag`, `last_modified`
2. **`web_edges`**:
   - `id`, `snapshot_id`, `niche`, `source_url`, `target_url`, `source_domain`, `target_domain`, `edge_type` (`internal_body`, `internal_nav`, `cross_domain`, `serp_rank`, `semantic_knn`), `anchor_text`, `weight`
3. **`web_domains`**:
   - `domain` (PK), `niche`, `archetype` (`local_service`, `national_brand`, `directory`, `forum`, `editorial`), `cc_release`, `cc_pagerank`, `cc_hc_rank`, `crux_rank`, `tranco_rank`, `dfs_backlink_rank`, `dfs_updated_at`
4. **`edit_events`** (first-class causal training & evaluation rows):
   - `id`, `url`, `domain`, `search`, `niche`, `source` (`historical_wayback`, `historical_cc`, `live_sweep`, `gsc_seed`)
   - `before_version_id`, `after_version_id`, `t1_date`, `edit_detected_date`, `t2_date`, `t3_28d_date`
   - `rank_before`, `rank_after`, `rank_after_28d`, `rank_delta` (`rank_before - rank_after`; positive = improved)
   - `domain_median_delta` (confounder control), `in_core_update_window` (Boolean), `is_control` (Boolean — 1:1 matched flat non-movers)
   - `diff_features_json`, `edit_category` (`content_expansion`, `title_h1_retargeting`, `table_faq_schema`, `freshness_refresh`, `internal_linking`, `pruning`, `template_redesign`, `cosmetic_noise`, `no_edit`)

### Task 0.3 — Implement HTML Hygiene & Quarantine (`src/aeo/ranksim/hygiene.py`)
- Quarantine Cloudflare/WAF/CAPTCHA `bot_block`, `soft_404`, empty JS `<div id="root">` `js_shell`, and `login_wall` pages before any feature extraction.
- Extract clean `main_text` with `trafilatura.extract(..., include_tables=True, favor_precision=True)` while parsing full DOM `<a href>` with BeautifulSoup/lxml to separate `internal_nav` (`header`/`nav`/`footer`) from `internal_body` (`main`/`article`).
- Compute `main_text_sha256` on normalized body text so volatile CSRF tokens or sidebar timestamps never trigger false edit events.

---

## 2. Phase 1 — Build & Visually Expose the Category Web (`/web`) (`$0`, Days 1–3)

**Objective:** Build the full interconnected **Category Web crawler** and the **interactive `/web` visual explorer** (plugged right into `serve.py` / `workspace_ui.py`), smoke-tested on free public data first, then automatically enriched as Phase 2 pulls real niche SERPs.

### Task 1.1 — Full-Category Sitemap & Link Web Crawler (`src/aeo/ranksim/category_web.py`)
- **Input domains:** Strictly discovered from real SERP tables (`data/forecast/cache/panel_labs/`, `data/forecast/scoreboard.db` clean readings, and `forecast/sources/panel.py`) — NEVER guessed and NEVER `smartcrewhq.com` (`EXCLUDED_SITES` hard-enforced!).
- **Smart per-host crawl budgets:**
  - Niche business / publisher domains (`local_service`, `national_brand`, `editorial`): crawl `sitemap.xml` (including nested sitemap indexes) + BFS depth 3, cap **300–500 pages/host** (prioritizing shallow service/location/guide pages).
  - Mega-directories & forums (`yelp.com`, `angi.com`, `thumbtack.com`, `homeadvisor.com`, `bbb.org`, `reddit.com`, `youtube.com`, `facebook.com`, `wikipedia.org`): **DO NOT crawl sitemaps** — fetch ONLY SERP-observed URLs (cap **50 pages/host**).
- **Polite async crawl engine:** `asyncio` + `httpx.AsyncClient(http2=True)`, global semaphore 25, **per-host lock + `1.0s` delay** (respecting `robots.txt`), sending `If-None-Match` / `If-Modified-Since` on refreshes.
- **Local Dense Embeddings & Semantic Layer (`$0`):**
  - Embed `title + h1 + headings + first 400 words` locally using `sentence-transformers/all-MiniLM-L6-v2` (cached by `main_text_sha256`), build top-5 `semantic_knn` edges (`cosine >= 0.55`).
- **Category Web Feature Extractor (feeds `forecast/features.py` & `preindex.py`):**
  - `cat_internal_pagerank` (weighting `internal_body` 3× over `internal_nav`), `cat_cross_domain_inlinks`, `cat_anchor_bm25`, `site_focus`, `site_radius`, `category_cluster_coverage`, `link_depth`, `orphan`, `cannibalization_score`, `domain_archetype`.
- **CLI command:** `python -m aeo.ranksim web crawl --niche plumbing --vendor-cap 300 --directory-cap 50`

### Task 1.2 — Interactive Category Web Explorer (`GET /web` & `GET /api/web.json`)
Wire into `src/aeo/ranksim/serve.py` and `src/aeo/ranksim/workspace_ui.py` (new template module `src/aeo/ranksim/web_ui.py`):
1. **`GET /api/web.json?niche=plumbing`**: Returns pre-laid-out `nodes`, `edges`, `domains` summary table, and `gaps` (semantic topic clusters where `>= 3` ranking competitors have interlinked pages).
2. **`GET /web`**: Standalone interactive Canvas/WebGL explorer (Sigma.js or Cytoscape.js, 60fps for 5,000+ nodes, zero frontend build step):
   - Switch between niches (`plumbing`, `roofing`, `hvac`).
   - Color nodes by domain/archetype; size by combined authority & top-10 visibility; dashed red ring for **orphan pages**; green/red halos for **historical winning/losing edits**.
   - Independent toggles for all 5 edge types (`Internal Body`, `Internal Nav`, `Cross-Domain`, `SERP Competition`, `Semantic Clusters`).
   - Click any node to open the **Inspector Drawer**: real vs. predicted positions, incoming/outgoing anchors, historical edit timeline (before/after summary + rank move), and one-click preview of adding an internal link or testing a draft edit.
3. Add a top-nav link `<a href="/web">Category Web</a>` alongside the existing workspace tabs.

### Phase 1 Verification (Use Grok Bot's Built-In Browser!)
- Seed `/web` with the existing free public panel domains (`python -m aeo.ranksim forecast panel build` + `web crawl --from-panel --max-domains 40 --vendor-cap 100`).
- Launch `python -m aeo.ranksim serve --port 8765`, open `http://127.0.0.1:8765/web` in Grok Bot's browser, verify zero console errors, working edge toggles, and working node drawer, and save a screenshot.

---

## 3. Phase 2 — Fund Accounts, Pass Marker 1 & Pull the 5,000-Search Historical Dataset (`$150`–`$175` Drawn, Days 3–7)

**Objective:** Execute Steps 1, 2, and 4 of `docs/plan/RUNBOOK.md` cleanly using the repo's built-in `forecast` commands, validate Marker 1 (clean reader `>= 92%` agreement), and pull the 30-month historical SERPs across all 3 niches.

### Task 2.1 — Account Setup & Mandatory `$1` Samples
1. Fund **DataForSEO** (`$150` Wave 1 / `$200` Full Plan) and **OpenRouter** (`$25` cap); configure local `.env` and Cloudflare R2 bucket `ranksim-archive` (`$0` free tier).
2. Approve budget in the scoreboard and run the mandatory `$1` samples first:
   ```bash
   python -m aeo.ranksim forecast budget approve --amount 150 --by James --note "Wave 1 DataForSEO top-up"

   # Sample 1: Clean Reader ($1)
   python -m aeo.ranksim forecast sample serp --searches data/forecast/cache/universe/marker1_candidates.txt --location-code 1026201 --execute

   # Sample 2: Historical SERPs ($1) — verify earliest month returned (audit E4!)
   python -m aeo.ranksim forecast sample historical-serps --searches data/forecast/cache/universe/marker1_candidates.txt --execute
   ```
   - Inspect sample results before proceeding (confirm altered-page rate and confirm whether Historical SERPs go back 24–30 months).

### Task 2.2 — Execute Marker 1 Clean Reader Test (`$10.80`)
```bash
# Freeze the 300-search Marker 1 list (100 plumbing + 100 roofing + 100 hvac)
python -m aeo.ranksim forecast marker1 sample \
  --candidates data/forecast/cache/universe/marker1_candidates.txt \
  --n 300 --out data/forecast/marker1_searches.txt
```
- Run **5 rounds spread across UTC Day A** (at least 3–4 hours apart via Grok Bot scheduled steps) + `forecast assemble --date <DayA>`.
- Run **5 rounds spread across UTC Day B** (~24 hours later) + `forecast assemble --date <DayB>`.
- Run:
  ```bash
  python -m aeo.ranksim forecast marker1 report --location-code 1026201
  python -m aeo.ranksim forecast export
  python -m aeo.ranksim forecast verify
  ```
- *Note on December 2026 Core Update:* Check `forecast updates show`. If Marker 1 runs while Google's December 2026 Core Update is mid-rollout and lands `< 92%`, log the result honestly and schedule one calm-week re-check 7 days after rollout ends (per `BUILD_PLAN_ROAD_TO_90.md`).

### Task 2.3 — Pull 30 Months of Historical SERPs for All 3 Niches (`~$18.00` Total!) + Expand Category Web
```bash
# Dry-run first, then execute (5,000 searches x 30 months @ $0.00012/SERP ≈ $18.00)
for u in universe_plumbing_US.parquet universe_roofing_US.parquet universe_hvac_US.parquet; do
  python -m aeo.ranksim forecast pull past-pages --universe data/forecast/cache/universe/$u --months 30
  python -m aeo.ranksim forecast pull past-pages --universe data/forecast/cache/universe/$u --months 30 --execute
done
```
- Run `forecast cohort build` (free NRD + RDAP + Common Crawl) + `sample traffic` (`$1`) + `pull traffic` (`$26.40`) + `pull positions --max-sites 2000` (`$48.00`) per `docs/plan/RUNBOOK.md` Step 4.
- **Sync free dated strength lists (`$0`):** `python -m aeo.ranksim forecast strength sync --all-due --fetch` (Common Crawl domain ranks, CrUX, Tranco).
- **Populate the real 3-Niche Category Web (`$0`):**
  ```bash
  for niche in plumbing roofing hvac; do
    python -m aeo.ranksim web crawl --niche $niche --from-past-pages --vendor-cap 300 --directory-cap 50
  done
  ```
  - Now `/web` visualizes the real interconnected sites, sitemaps, internal links, cross-domain citations, and SERP competition across all 3 target niches!

---

## 4. Phase 3 — Fast Historical Edit-Outcome Miner (`~$2–$10` LLM Spend, Days 6–10)

**Objective:** Mine **500–2,000+ verified real `(before_html, after_html, edit_diff -> rank_delta)` examples** directly out of the 5,000-search × 30-month `past-pages` pull from Phase 2 — **`$0` extra SERP spend!**

### Task 3.1 — Page-Specific Mover & 1:1 Matched Control Detector (`src/aeo/ranksim/edit_miner.py`)
Scan consecutive clean months `(M, M+1)` inside `data/forecast/cache/panel_labs/` across `plumbing`, `roofing`, and `hvac` (excluding altered-page months flagged post-Sept 2026 without repair per `PLAN_AUDIT.md` E3!):
1. **Movers:** URLs climbing or dropping `>= 3` positions (or entering/exiting Top 10) between `M` and `M+1`.
2. **1:1 Matched Flat Controls:** For every mover `(search, M -> M+1)`, sample 1 URL on the exact same `(search, M -> M+1)` with `|rank_delta| <= 1` so the model sees both **edits that worked** and **edits that did nothing**.
3. **Confounder Controls:**
   - Compute `domain_median_delta(domain, M -> M+1)` across all tracked searches for that domain.
   - Flag `in_core_update_window` using `forecast/sources/updates.py` (verified 2024–2026 Google Core & Spam Update dates).
   - Prioritize page-specific movers (`|rank_delta - domain_median_delta| >= 2.5`) during clean non-update months first!

### Task 3.2 — Free Historical HTML Diff Fetcher (`src/aeo/ranksim/archive_diff.py`)
For ONLY the prioritized Mover + Control `(url, M, M+1)` candidates (~2,000–4,000 unique URLs):
1. **Wayback Machine CDX API FIRST (`$0` — reachable from Grok Bot's cloud computer!):**
   ```text
   GET https://web.archive.org/cdx/search/cdx
     ?url={url}&output=json&fl=timestamp,original,statuscode,mimetype,digest,length
     &filter=statuscode:200&filter=mimetype:text/html&collapse=digest
     &from={M_minus_60d_YYYYMMDD}&to={M_plus_1_end_YYYYMMDD}
   ```
   - **Strict rate limit:** `<= 20 req/min` (`>= 3.0s` spacing, exponential backoff, descriptive `User-Agent`).
   - `collapse=digest` drops identical captures so you immediately know **whether the page actually changed** before downloading HTML!
2. **Strict Temporal Causality Check:** Require `cap_before.timestamp <= serp_M_date` (within 90 days) AND `serp_M_date < cap_after.timestamp <= serp_M_plus_1_date`. Also retain unchanged pairs (`no_edit`) for controls.
3. **Common Crawl Monthly CDX Fallback (`$0`):** If Wayback lacks a bracketed pair, query `index.commoncrawl.org` for crawls bracketing `M` and `M+1` and fetch exact WARC byte ranges from `data.commoncrawl.org`.
4. **Clean Raw HTML Fetch:**
   - **MANDATORY:** Always fetch Wayback HTML via `https://web.archive.org/web/{timestamp}id_/{original_url}` (with `id_`!).
   - Pass both snapshots through `hygiene.py`; discard immediately if either is `quarantined`.
   - Store clean pairs in `web_page_versions` and `edit_events`.

### Task 3.3 — Deterministic + DeepSeek V4.1 Flash Edit Diff Extractor (`src/aeo/ranksim/edit_features.py`)
- Compute deterministic diffs (`$0`): `pct_text_changed`, `delta_word_count`, `title_changed`, `delta_bm25_title/h1/headings/body/bm25f`, `delta_h2_count`, `delta_table_count`, `added_faq`, `added_schema_types`, `delta_internal_links`, `delta_external_links`, `delta_embedding_query_cosine`, `delta_cat_internal_pagerank`, `updated_date_refreshed`.
- For non-cosmetic edits (`pct_text_changed >= 0.02`), classify via OpenRouter **`deepseek/deepseek-v4.1-flash-1017`** (`temperature=0`, cached by `(before_sha256, after_sha256, search)` — `< $2` for 2,000 edits!) returning `edit_category`, `intent_alignment_delta`, `specificity_depth_delta`, `before_relevance`, `after_relevance`, and 1-sentence summary.

---

## 5. Phase 4 — Live Anti-Rot Rolling Engine & Optional Wave 2 Seed Sites

### Task 4.1 — Atomic Same-Day Live Sweep + Auto Edit Diffing (`src/aeo/ranksim/live_web_sweep.py`)
Extend `forecast read-round` / `assemble` with a post-assemble hook (`python -m aeo.ranksim web sync-sweep --date YYYY-MM-DD`):
1. Immediately after `forecast assemble` finishes on a UTC date, politely fetch the unique top-20 URLs from that day's clean readings (`If-None-Match` / `If-Modified-Since`, `html_age_days = 0.0`).
2. Run `hygiene.py`, store new `web_page_versions` (sync compressed `zstd` archives to Cloudflare R2 `ranksim-archive`).
3. Whenever `main_text_sha256` changes compared to the previous sweep, automatically log a live `edit_events` row (`source="live_sweep"`) and backfill `rank_after` / `rank_after_28d` on previously logged live edits!
4. Run biweekly on the 300-search panel (`~$5.40` per 5-round clean sweep across 300 searches, or `$0.48` per single-pull lightweight check on 800 searches) so the dataset never rots.

### Task 4.2 — Wave 2: Launch the 10 Seed Sites (For Markers 4 & 5 Day-90 Real Outcomes, `$120` Domains + `~$58` Readings)
Once Wave 1 proves Marker 1 + Category Web + Historical Backtests (Markers 2–3), register 10 small clean domains across `plumbing` (4), `roofing` (3), and `hvac` (3) (`~$120`), build 10–15 real helpful pages each, connect Search Console on Day 1, and execute `docs/plan/RUNBOOK.md` Steps 3, 7, and 9 (`forecast seeds pick / validate / freeze / register`, weekly `read-round` + `assemble`, daily `forecast due`, `upload`, `update`, and nightly `grade`).

---

## 6. Phase 5 — Training, Category Web Ablations & Edit-Outcome Validation

### Task 5.1 — Train & Freeze the Official Forecast Bundle (Markers 2 & 3)
Follow `docs/plan/RUNBOOK.md` Steps 5–6 strictly (preserving commit/push & single-look preregistration checks!):
```bash
python -m aeo.ranksim forecast paid cells \
  --cohort data/forecast/cache/newsites/cohort_real.parquet \
  --pages data/forecast/cache/newsites/pages_real.jsonl \
  --universe data/forecast/cache/universe/universe_plumbing_US.parquet \
  --universe data/forecast/cache/universe/universe_roofing_US.parquet \
  --universe data/forecast/cache/universe/universe_hvac_US.parquet

python -m aeo.ranksim forecast paid join --set data/forecast/cache/trainingset/cells
python -m aeo.ranksim forecast paid train --set data/forecast/cache/trainingset/cells --name paid-v1
python -m aeo.ranksim forecast cohort-backtest freeze --set data/forecast/cache/trainingset/cells --bundle paid-v1
# Commit & push frozen design before scoring:
python -m aeo.ranksim forecast cohort-backtest score --set data/forecast/cache/trainingset/cells --bundle paid-v1
```

### Task 5.2 — Category Web Feature Ablation Study (`docs/ABLATION_RESULTS.md`)
Measure held-out accuracy across **both** query-grouped CV AND strict **niche-disjoint CV** (train on 2 niches, test on the 3rd held-out niche!):
- **Tier 0:** Existing `forecast` baseline features (site strength + content match + trust).
- **Tier 1:** + Local dense embeddings (`all-MiniLM-L6-v2`).
- **Tier 2:** + Full **Category Web** features (`cat_internal_pagerank`, `cat_cross_domain_inlinks`, `cat_anchor_bm25`, `site_focus`, `site_radius`, `category_cluster_coverage`, `orphan`, `link_depth`, `cannibalization_score`, `domain_archetype`).
- **Tier 3:** + Cached DataForSEO Backlinks Summary (for unique domains in the 3 niches) + DeepSeek V4.1 Flash semantic relevance.
- Keep ONLY features that genuinely improve held-out CV cleanly.

### Task 5.3 — Edit-Outcome Backtest & Delta Model (`src/aeo/ranksim/edit_eval.py`)
Evaluate cleanly on `edit_events` (filtering `in_core_update_window=True` and `|domain_median_delta| >= 3` confounders):
1. **Counterfactual Ranker Test:** Score `(before_html, after_html)` with models trained strictly on earlier dates & other domains; report **Directional Edit Accuracy** (`>= +3` vs `<= -3` moves) and ROC-AUC vs. matched flat controls.
2. **Direct Edit-Delta Model:** Train regularized LightGBM on `diff_features_json + pre_edit_rank + category_web_context` to predict `P(rank_improves >= 2)` and `expected_rank_delta` using a **strict temporal split** (train on earlier months, test on newest months + live sweeps).
3. **Publish `docs/EDIT_OUTCOME_FINDINGS.md`** ("What Edits Actually Work Across Plumbing, Roofing & HVAC") and surface live edit evidence inside `/web` and the preindex site board (`workspace_ui.py`).

---

## 7. Execution Checklist & Approval Gates

- [ ] **Gate 0 (`$0`):** Branch `feat/category-web-and-edit-engine` checked out from `feature/preindex-site-board`; all 988+ existing tests green; 5,000 real searches built across `plumbing`, `roofing`, `hvac` (`forecast universe build`); `EXCLUDED_SITES = {"smartcrewhq.com"}` verified.
- [ ] **Gate 1 (`$0`):** `hygiene.py`, `web_store.py`, `category_web.py`, and interactive `/web` explorer built and verified in Grok Bot's browser with screenshots.
- [ ] **Funding Gate (Wave 1: `$175`):** DataForSEO funded (`$150`), OpenRouter funded (`$25` cap), Cloudflare R2 bucket `ranksim-archive` created (`$0`).
- [ ] **Gate 2 (`~$13`):** `$1` samples (`serp`, `historical-serps`) passed; Marker 1 300-search 2-day test completed & scoreboard exported/verified.
- [ ] **Gate 3 (`~$95`):** 5,000 searches × 30-month `past-pages` (`$18`), 20k `traffic` (`$26.40`), 2k `positions` (`$48`), free dated strength sync (`$0`), and full 3-niche Category Web crawl (`$0`) completed.
- [ ] **Gate 4 (`~$2–$10` OpenRouter):** Historical Edit Miner finished (`>= 500–2,000` clean `edit_events` + matched controls from Wayback `collapse=digest`/`id_` + Common Crawl); live post-sweep edit tracker scheduled.
- [ ] **Gate 5:** Paid backtests (Markers 2–3), Category Web ablations (`docs/ABLATION_RESULTS.md`), and Edit-Outcome evaluation (`docs/EDIT_OUTCOME_FINDINGS.md`) published; PR opened cleanly against `feature/preindex-site-board`.
- [ ] **Optional Wave 2 Gate (`+$170` -> `$345` total, `$500` ceiling):** Register 10 seed domains (`$120`) + top up DataForSEO (`+$50`) to launch the 90-day live seed cohort for Markers 4 & 5.
