# Category Web Vision & Anti-Rot Data Plan

> **Core Thesis:** Google does not rank isolated pages in a vacuum. It ranks pages inside an interconnected **Category Web** — full sites, sitemaps, internal hierarchies, cross-domain citations, semantic neighborhoods, and shared SERP battles. To predict whether a pre-publish edit will actually move a page up in Google, `Ranksim` needs two things:
>
> 1. **A complete, visible Category Web** connecting our site, every category competitor's pages, their links, and the queries they fight over.
> 2. **Fast, non-rotting Edit-Outcome data** — real `(before_html, after_html, edit_diff -> rank_delta)` observations collected cheaply (target budget: **\$0–\$300/year**), never a static dump that decays.

---

## 1. The Category Web ("Everything Connected")

Right now, [linkgraph.py](../src/aeo/ranksim/linkgraph.py) defaults to tiny caps (`max_fetches=60`, `max_nodes=140`, `max_per_host=4`), capturing only a sparse fragment of the market. That leaves most site-wide signals noisy or empty.

The **Category Web** scales this into a complete, inspectable map of the entire category:

### Nodes
1. **Page Nodes:** Every sitemap & crawled page for our domain (`smartcrewhq.com`) plus every category competitor domain (starting from [smartcrew/competitors.csv](../smartcrew/competitors.csv) and expanding as SERPs scale).
   - *Per-host caps:* Crawl vendor/competitor sites deeply (up to 1,500–2,000 pages per host via `sitemap.xml` + BFS). Cap mega-directories/forums (`g2.com`, `capterra.com`, `reddit.com`, `facebook.com`) at ~100–200 relevant pages so they don't dominate storage or distort site-wide metrics.
2. **Domain Cluster Nodes:** Aggregated host/domain records carrying web-wide authority (Common Crawl Web Graph PageRank + Harmonic Centrality + cached DataForSEO Backlinks), topical focus (`site_focus`, `site_radius`), and domain archetype (`vendor`, `directory`, `forum`, `editorial`).
3. **Query / SERP Nodes:** Every tracked query connected to its real Google top-10 URLs, with position, snapshot date, and rank movement delta.

### Four Connected Edge Layers
| Layer | Edge Type | Signals Unlocked |
| --- | --- | --- |
| **1. Internal Site Links** | `page A -> page B` (same host, tagged `nav` vs `body`, with anchor text) | True internal PageRank, click depth from homepage, orphan detection, hub/spoke structure, internal anchor BM25 |
| **2. Cross-Domain Links** | `page A -> page B` (different hosts, with anchor text) | Real in-category citation structure, partner/integration networks, who links to whom |
| **3. SERP Competition Edges** | `query <-> page @ position` (timestamped) | Co-ranking neighborhoods, head-to-head rivals, domain share of voice, cannibalization detection |
| **4. Semantic Similarity Edges** | Top-*k* nearest neighbors by page embedding cosine | Topical clusters, white-space content gaps, exact cluster coverage (`how completely does this domain cover the category?`) |

### Making the Category Web Visible (`/web`)
Building the graph is only half the value — **people need to see it**.

Upgrade the minimal `_map_svg` in [demo.py](../src/aeo/ranksim/demo.py) into an interactive **Category Web Explorer** served at `/web` (backed by `/api/web.json`):
- **Clustered visual web:** Pages grouped/colored by domain (our site highlighted against competitors and directories), sized by PageRank or top-10 SERP visibility.
- **Interactive layer toggles:** Toggle Internal Links, Cross-Domain Links, SERP Competition, Semantic Clusters, Orphan Pages, and Winning/Losing Historical Edits.
- **Click-to-inspect side panel:** Click any page node to view its real vs. predicted ranks, incoming/outgoing anchors, content/edit timeline, and simulated rank delta if you add an internal link or ship a draft edit.
- **Category Gap View:** Instantly see clusters where competitors have dense, interlinked page hubs and our site has thin coverage or orphan pages.

---

## 2. Solving Data Rot: The \$0–\$300 Data Architecture

Buying a single static SERP scrape from Serper or similar credit packs leads to **data rot**:
1. **Single-pull noise:** One snapshot cannot separate real rank signal from Google's daily volatility or geo/cache drift.
2. **SERP-to-HTML time skew:** Joining a SERP from today with HTML crawled months ago (or vice versa) poisons training features.
3. **Algorithm & credit rot:** Static snapshots decay after every Google Core Update (and prepaid credit packs like Serper expire after 6 months).

### Anti-Rot Principles
- **Free, slow-rotting foundation (\$0):** Get web-wide domain authority and baseline archives from open monthly datasets rather than paying enterprise SEO vendors.
- **Pay-as-you-go, never-expiring rolling stream (\$300 over 12 months):** Use **DataForSEO** (no subscription, \$50 minimum deposit, balance never expires, exact US/desktop/language pinned) for small, repeatable sweeps instead of a one-time dump.
- **Atomic same-day capture:** Every SERP snapshot is locked to HTML fetched the **same day** under one `snapshot_id`.
- **Content-hash versioning (`content_sha256`):** Never overwrite old HTML in `rs_pages`. Store immutable page versions so every edit is diffable.
- **Recency decay & consensus filtering:** Train LambdaMART with exponential recency weights (60–90 day half-life) and filter/down-weight volatile pairs that flip between adjacent sweeps.

---

## 3. How to Get Real Edit-Outcome Data FAST (Without Burning Money)

To train `Ranksim` on **what edits actually move Google up vs. down** (closing Section 4 of [ACCURACY_PLAN.md](../ACCURACY_PLAN.md)), run a **two-track system**:

### Track A — Fast Historical Edit Miner (Results in 2–5 days, ~\$15–\$50 total)
Instead of waiting 6 months to observe competitor edits, mine the last 12 months of real edits that *already happened*:

1. **Pull 12 months of historical SERPs cheaply:**
   - Use DataForSEO Labs `POST /v3/dataforseo_labs/google/historical_serps/live` (**\$0.00012 per monthly SERP snapshot**).
   - 500–1,000 category queries × 12 months = 6,000–12,000 monthly SERPs ≈ **\$1–\$5** in raw item cost (well under \$25 even with multi-niche expansion).
2. **Detect rank movers + matched flat controls:**
   - Flag URLs where Google rank moved by `|rank(M+1) - rank(M)| >= 3` positions (or entered/exited top 10).
   - Sample **1:1 matched controls** (URLs on the exact same query & month that moved `<= 1` position) so the model learns from *both* edits that worked and edits that did nothing.
3. **Pull historical HTML diffs ONLY for movers & controls (FREE):**
   - Query the **Wayback Machine CDX API** (`https://web.archive.org/cdx/search/cdx`) with `filter=statuscode:200&collapse=digest`. `collapse=digest` drops duplicate captures and returns **only the dates when the page HTML actually changed**.
   - Fallback to **Common Crawl monthly CDX indexes** (`index.commoncrawl.org`) for URLs missing in Wayback.
   - Fetch raw archived HTML using Wayback's `id_` suffix (`/web/{timestamp}id_/{url}`) so no Wayback toolbar HTML pollutes extraction.
   - **Strict causal date check:** Keep an edit event only when `ts_before <= month_t1 < ts_edit <= month_t2` (the edit happened *before* the measured rank move, never after).
4. **Control for confounders:**
   - Compute `domain_median_delta` across all tracked queries for that domain in `M -> M+1`, and tag Google Core Update windows. Separate genuine **page-level edit wins** from site-wide algorithm hits.
5. **Merge first-party Google Search Console data (FREE, zero noise):**
   - For SmartCrew (and any owned/partner sites), join 16 months of free GSC daily query/URL/position history against real Git/CMS publish dates for exact before/after validation.

### Track B — Live Rolling Capture Engine (Runs automatically forever, ~\$3–\$8/month)
Starting Day 1 in parallel with Track A, run a lightweight biweekly sweep so the dataset **never rots**:

1. **SERP Sweep:** Submit the 500–1,000 query panel to DataForSEO **Standard Queue** (**\$0.60 / 1,000 top-10 SERPs**, uncached real-time Google crawl, ~45 min turnaround).
2. **Same-Day HTML + Sitemap Diff:** As soon as SERPs land, fetch the top-10 URLs (and incremental competitor sitemap updates via `ETag` / `If-Modified-Since`) the same day.
3. **Automatic Edit Event Detection:** Whenever `main_text_sha256` changes between sweep `T-1` and sweep `T`, record an `rs_edit_events` row with the full structural diff and measure rank at `T`, `T+14d`, and `T+28d`.
4. **Noise Ceiling Calibration:** Run Day 1 + Day 7 sweeps immediately and execute `python -m aeo.ranksim noise` to measure Google's true week-to-week agreement ceiling.

---

## 4. Free Foundation + Exact Budget Breakdown (`$125` Upfront / `$250` 12-Month Cap)

> **Verified Dec 2026 Pricing Notes:**
> - **DataForSEO** removed its `$100/mo` Backlinks API commitment on July 1, 2026 — all APIs (SERP Standard Queue, Labs Historical SERPs, and Backlinks Summary) share **one pay-as-you-go balance** (`$50` minimum top-up, balance **never expires**).
> - **OpenRouter** serves **`deepseek/deepseek-v4.1-flash-1017`** (1M context) at roughly `$0.09–$0.15` / 1M input and `$0.18–$0.60` / 1M output tokens.
> - **Cloudflare R2** includes **10 GB/month free storage** (~60–80 GB raw HTML compressed with `zstd`), 1M writes, 10M reads, and `$0` egress (`$0.015`/GB-mo beyond 10 GB).

| Component | Source / Endpoint | Upfront Auth | 12-Month Cap | Refresh Cadence |
| --- | --- | --- | --- | --- |
| **Web-Wide Authority Graph** | Common Crawl Web Graph (`cc-main-2026-sep-oct-nov`, 145.6M domains, PageRank + Harmonic Centrality) | **`$0`** | **`$0`** | Monthly (free) |
| **First-Party Edit & Click Data** | Google Search Console CSV/API (optional bonus — pipeline does not block on it) | **`$0`** | **`$0`** | Daily if connected |
| **Historical HTML Diffs** | Wayback Machine CDX (`collapse=digest`, `id_`) + Common Crawl CDX | **`$0`** | **`$0`** | On-demand (`<= 20 req/min`) |
| **Category Sitemap Crawls & Local Embeddings** | Polite async `httpx` crawler + local `all-MiniLM-L6-v2` embeddings | **`$0`** | **`$0`** | Biweekly incremental |
| **DataForSEO Balance** *(SERPs + Historical SERPs + Backlinks)* | • Labs Historical SERPs (`$0.00012`/SERP, 800 queries × 12 mo ≈ `$1.50–$5`)<br>• Standard Queue Rolling Panel (`$0.60`/1k SERPs, 800 queries × 27 sweeps ≈ `$13/yr`)<br>• Backlinks Summary (`$0.024`/unique domain, ~1,500–2,000 domains cached 90d ≈ `$72–$96`) | **`$100`** | **`$150`** | Historical bootstrap + biweekly SERPs + quarterly backlinks |
| **OpenRouter Balance** *(DeepSeek V4.1 Flash)* | `deepseek/deepseek-v4.1-flash-1017` for `judge.py` + edit-diff taxonomy, cached by `(query, main_text_sha256)` | **`$25`** | **`$50`** | Only on new/changed page hashes |
| **Cloudflare R2 Archive Storage** | Free tier covers first 10 GB compressed (~60–80 GB raw HTML); 100 GB compressed = `$1.35/mo` | **`$0`** | **`$25`** | Continuous (`$0` egress) |
| **Buffer / Reserve** | Headroom for adding extra niches or post-Core-Update re-sweeps | **`$0`** | **`$25`** | Only if needed |
| **TOTAL AUTHORIZATION** | **Full living, non-rotting Category Web + Edit Engine** | **`$125`** | **`$250`** | Continuous (12 months) |

---

## 5. Data Hygiene Rules (Non-Negotiable)

1. **Quarantine garbage fetches:** Detect soft-404s, Cloudflare/WAF block pages, login walls, and empty client-side JS shells (`<div id="root">`) before feature extraction. Mark them `quarantined` — never train on them as real pages.
2. **Separate main body from site chrome:** Use clean main-content extraction (`trafilatura`) for BM25, word count, `originality`, and `site_focus`, while keeping full raw DOM `<a href>` parsing for the Category Web link graph.
3. **Canonicalize & deduplicate:** Normalize URLs, resolve redirect chains, follow `<link rel="canonical">`, and detect near-duplicates (`simhash`) before computing internal PageRank.
4. **Honest evaluation only:** Always report held-out **query-grouped AND domain-grouped** metrics plus **temporal edit-outcome accuracy** (train on earlier months, evaluate on recent months). Never fill missing HTML or scores with invented defaults.

---

## 6. Execution Playbook

For the complete, step-by-step autonomous engineering instructions designed for **Grok Bot**, see [GROK_BOT_INSTRUCTIONS.md](../GROK_BOT_INSTRUCTIONS.md).
