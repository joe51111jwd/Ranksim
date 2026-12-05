# Category Web Vision & Anti-Rot Edit-Outcome Data Plan

> **Important Branch & Scope Note:**
> - Active codebase branch: **`feature/preindex-site-board`** (PR #12), which contains the full 7-part `src/aeo/ranksim/forecast/` package (42,200+ lines, 988 passing tests), `src/aeo/ranksim/preindex*.py`, and the master build plan under `docs/plan/` (`BUILD_PLAN_ROAD_TO_90.md`, `RUNBOOK.md`, `IMPLEMENTATION_SPEC.md`, `PLAN_AUDIT.md`, `STATUS.md`, `PUBLIC_DATA_CATALOG.md`).
> - **Client Exclusion Rule (Strictly Enforced):** Per `docs/plan/BUILD_PLAN_ROAD_TO_90.md` and `src/aeo/ranksim/forecast/config.py` (`EXCLUDED_SITES = frozenset({"smartcrewhq.com"})`), **SmartCrew is a client and is NEVER used for searches, training, Category Web crawls, or tests.**
> - **Target Searches Come From the Repo's Built-In Universe Builder:** Every target search is generated deterministically across **3 agency-grade niches (`plumbing`, `roofing`, `hvac`)** pinned to **Austin, TX (`location_code = 1026201`)** using `python -m aeo.ranksim forecast universe build` (Kaggle `caiquedourado/google-keywords-dataset` + DataForSEO keyword samples + frozen `UniverseRule` brand/navigational exclusion + equal `easy` / `medium` / `hard` difficulty terciles) — **zero invented or guessed queries.**

---

## 1. The Category Web ("Everything Connected")

`Ranksim`'s existing forecast system already models individual pages, dated site-strength lists (Common Crawl, CrUX, Tranco), and trust/placement curves — but Google ranks pages **inside an interconnected Category Web** of full sites, sitemaps, internal hierarchies, cross-domain citations, semantic topic neighborhoods, and shared SERP battles.

Building and visually exposing the **Category Web** plugs directly into `feature/preindex-site-board` (`src/aeo/ranksim/forecast/` and `workspace_ui.py` / `serve.py`):

### Nodes (Scoped Strictly to the 3 Target Niches — Never SmartCrew)
1. **Page Nodes:** Full sitemaps and crawled pages for the real competing domains observed in our **5,000-search niche universes** (`plumbing`, `roofing`, `hvac`) and live `forecast read-round` clean readings.
   - *Per-host caps:* Crawl real niche service/business/publisher sites deeply (`sitemap.xml` + BFS, up to 500–1,500 pages/host). Cap mega-directories/aggregators (`yelp.com`, `angi.com`, `thumbtack.com`, `homeadvisor.com`, `bbb.org`, `reddit.com`, `youtube.com`) at ~50–100 SERP-observed URLs so they never blow up storage or distort site-wide metrics.
2. **Domain Cluster Nodes:** Aggregated host/domain records carrying dated `as-of` authority from `forecast strength sync` (Common Crawl Web Graph PageRank + Harmonic Centrality, CrUX popularity buckets, Tranco ranks), topical focus (`site_focus`, `site_radius`), and domain archetype (`local_service`, `national_brand`, `directory`, `forum`, `editorial`).
3. **Query / SERP Nodes:** Every tracked search in the 3 niche universes linked to its real Google top-50/top-10 positions (timestamped, difficulty tercile `easy`/`medium`/`hard`, and rank movement delta).

### Four Connected Edge Layers
| Layer | Edge Type | Signals Unlocked |
| --- | --- | --- |
| **1. Internal Site Links** | `page A -> page B` (same host, split `internal_body` vs `internal_nav`, with anchor text) | True internal PageRank, click depth from homepage, orphan detection, service/location hub structure, internal anchor BM25 |
| **2. Cross-Domain Links** | `page A -> page B` (different hosts, with anchor text) | Real in-category citation structure, local/trade association links, who links to whom |
| **3. SERP Competition Edges** | `search <-> url @ position` (timestamped clean readings) | Co-ranking neighborhoods, head-to-head rivals, domain share of voice, same-site cannibalization |
| **4. Semantic Similarity Edges** | Top-*k* nearest neighbors by local dense embedding cosine | Topical clusters, white-space category gaps, exact cluster coverage (`category_cluster_coverage`) |

### Making the Category Web Visible (`/web`)
Add an interactive **Category Web Explorer** at `GET /web` (backed by `GET /api/web.json`) right alongside the existing preindex workspace UI in `serve.py` / `workspace_ui.py`:
- **Clustered visual web:** Pages grouped/colored by domain & archetype, sized by authority/SERP visibility, with dashed rings on orphan pages and green/red halos on recent rank climbers/droppers.
- **Interactive layer toggles:** Toggle Internal Body Links, Internal Nav Links, Cross-Domain Links, SERP Competition, Semantic Topic Clusters, Orphan Pages, and Historical Winning/Losing Edits.
- **Click-to-inspect drawer:** Inspect any node's live vs. predicted positions, incoming/outgoing anchors, historical edit timeline, and simulated impact of adding an internal link or shipping a page edit.

---

## 2. Anti-Rot Data & Fast Edit-Outcome Mining (Layered on `BUILD_PLAN_ROAD_TO_90.md`)

Static one-off Serper scrapes rot quickly (single-pull altered-page spells — up to 28–30% altered pages since Sept 2026 per `PLAN_AUDIT.md` E3 — SERP-to-HTML time skew, and Core Update drift). `feature/preindex-site-board` already solves live SERP cleanliness with **DataForSEO Standard Queue + 5 rounds/day + `resolve_poisoned_results` + pinned city (`1026201` Austin, TX) + dated `as-of` strength lists**.

To capture **real edit-to-rank causal data FAST** (days, not months) **without paying twice for SERPs**:

### Track A — Fast Historical Edit Miner (`$0` Extra SERP Cost!)
`forecast pull past-pages` in `BUILD_PLAN_ROAD_TO_90.md` ALREADY pulls **5,000 searches × 30 months** of DataForSEO Labs Historical SERPs (`$18.00` total, `$0.00012`/monthly SERP)! We mine real edit outcomes directly out of that exact pull:

1. **Detect page-specific movers + 1:1 matched flat controls:**
   - Across consecutive clean months `(M, M+1)` in `data/forecast/cache/panel_labs/`, identify URLs moving `|pos(M+1) - pos(M)| >= 3` (or entering/exiting top 10), paired 1:1 with flat controls (`|delta| <= 1`) on the exact same `(search, M -> M+1)`.
   - Filter confounders using the repo's Google update calendar (`src/aeo/ranksim/forecast/sources/data/google_updates.json` + `data/google_updates.json`, including verified 2025–2026 Core/Spam Updates and the Dec 2026 Core Update) and `domain_median_delta` (separating page edits from site-wide domain hits).
2. **Pull historical HTML diffs ONLY for movers & controls (FREE via Grok Bot's network):**
   - *Note:* `PUBLIC_DATA_CATALOG.md` noted that the earlier sandbox could not reach Wayback Machine; **Grok Bot's persistent cloud computer CAN.**
   - Query Wayback Machine CDX (`https://web.archive.org/cdx/search/cdx?filter=statuscode:200&collapse=digest`, `<= 20 req/min`) first — `collapse=digest` reveals **only captures where HTML actually changed** before downloading any HTML.
   - Fallback to Common Crawl monthly CDX (`index.commoncrawl.org`) + WARC byte ranges.
   - **Always fetch raw Wayback HTML with the `id_` suffix** (`/web/{timestamp}id_/{url}`) so no Wayback toolbar pollutes extraction.
   - **Strict temporal causality:** Keep only pairs where `ts_before <= M < ts_edit <= M+1` (edit strictly precedes rank move; never leak future HTML!).
3. **Quarantine & extract structured edit diffs:**
   - Discard soft-404s, Cloudflare/WAF block pages, login walls, and empty JS shells (`hygiene.py`).
   - Compute deterministic structural/relevance diffs (`delta_word_count`, `title_changed`, `delta_bm25_*`, `delta_h2_count`, `delta_table_count`, `added_faq`, `added_schema`, `delta_internal_links`, `delta_embedding_cosine`) + cheap hash-cached edit classification via OpenRouter **`deepseek/deepseek-v4.1-flash-1017`** (`~$0.09–$0.15`/1M in, `$0.18–$0.60`/1M out).

### Track B — Live Rolling Edit Capture (Zero Extra SERP Cost!)
Every scheduled `forecast read-round` + `assemble` sweep on the tracked niche & seed searches automatically triggers same-day polite HTML fetches (`ETag` / `If-Modified-Since`) stored as **immutable `rs_page_versions`** (`main_text_sha256`). Whenever a ranking URL's main text hash changes between sweeps, an `rs_edit_events` row is logged automatically and graded at `T+14d` and `T+28d` — guaranteeing **zero SERP-to-HTML skew and zero data rot** permanently.

---

## 3. Exact Verified Budget & Authorization Summary (Aligned with `BUILD_PLAN_ROAD_TO_90.md` + `PLAN_AUDIT.md`)

| Budget Line | Cash Needed Now | Hard Ceiling | Notes |
| --- | --- | --- | --- |
| **DataForSEO Balance** *(pay-as-you-go, `$50` steps, never expires; `$100/mo` Backlinks minimum removed Jul 2026)* | **`$200`** *(or `$150` API-first before seed sites)* | **`$250`** | Covers `$3` samples + `$10.80` Marker 1 + `$18.00` 5,000 searches × 30 mo Historical SERPs + `$26.40` 20k traffic curves + `$48.00` 2k ranked positions + `$68–$82` clean readings (`resolve_poisoned_results` ON) |
| **OpenRouter Balance** (`deepseek/deepseek-v4.1-flash-1017`) | **`$25`** | **`$50`** | Hash-cached edit-diff taxonomy + semantic relevance scoring (`~$0.09–$0.15`/1M in, `$0.18–$0.60`/1M out) |
| **Cloudflare R2** (`ranksim-archive`) | **`$0`** | **`$25`** | Free tier: 10 GB/mo (`~60–80 GB` `zstd`-compressed raw HTML), `$0` egress; `$0.015`/GB-mo beyond 10 GB |
| **Common Crawl Web Graph, CrUX, Tranco, Kaggle Keywords, Wayback CDX** | **`$0`** | **`$0`** | 100% free open datasets |
| **10 Seed-Site Domains** *(Step 3 of `BUILD_PLAN_ROAD_TO_90.md`, needed for Marker 4 & Marker 5 day-90 real grading)* | **`$120`** *(optional in Wave 1 if running API/Category Web/Edit Miner first)* | **`$180`** | 10 domains @ `~$12` across `plumbing`, `roofing`, `hvac` (reserve covers +5 fallback domains if needed) |
| **TOTAL AUTHORIZATION** | **`$345` (`$350` full plan)** or **`$175` API-first** | **`$500`** | Matches `PLAN_AUDIT.md` E8 (`~$350` cash-out, `$500` ceiling with all fallbacks) |

---

## 4. Execution Playbook

For the complete, step-by-step autonomous engineering instructions designed for **Grok Bot** (starting directly on `feature/preindex-site-board`), see [GROK_BOT_INSTRUCTIONS_V2.md](../GROK_BOT_INSTRUCTIONS_V2.md).
