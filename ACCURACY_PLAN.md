# Accuracy plan

Predicted agreement with labeled Google results. These are not live ranks.

Pairwise accuracy is the number that has to move. 0.70 is the bar for a product that can say a draft beats a competitor without a shrug.

## Why small labeled sets are only the start

Small single-niche SERP files leave too few held-out pairs to separate signal from noise, and blocked URLs (403s, forums, review directories) leave gaps when HTML is missing. Heading and body matches of zero are stored as missing, directional text features are monotone, and pages under 150 words rank behind fuller pages so thin shells cannot win on a missing-value artifact.

## 1. Scale the labeled set to 300+ queries

Hold out by query, so more queries is the lever, not more copies of one query. Spread them across several niches using real top-10s (ten URLs per query).

Collection is a pluggable `SerpProvider`. Google order comes from:

- `DATAFORSEO_LOGIN` and `DATAFORSEO_PASSWORD` (already wired; recommended for pay-as-you-go rolling sweeps and historical SERPs).
- `SERPER_API_KEY` (already wired; posts to `https://google.serper.dev/search`).
- `SERPAPI_KEY` (already wired).

`BRAVE_API_KEY` is not Google and is not accepted as a label source. With no key, collect refuses to invent a top 10.

## 2. Daily snapshots and the noise ceiling

Google's own order moves. If two snapshots of the same queries only agree 0.80 of the time, a model at 0.85 is fitting noise. The metric is `python -m aeo.ranksim noise day-one.csv day-two.csv`. It reports pairwise agreement, how often the top URL is the same, and the mean absolute position change, on URLs present both days.

One snapshot cannot estimate that. A snapshot compared with itself is a perfect match, and the command says so. It is not a noise ceiling. You need the same queries exported again on a later day.

## 3. Backlinks and domain authority

Web-wide backlinks are not in the crawl. The authority feature stays empty unless `RANKSIM_AUTHORITY=dataforseo` and the DataForSEO login above is set (or the free Common Crawl Monthly Web Graph is synced). Until then it is not a measured accuracy gain.

The link crawl does add in-crawl signals: internal PageRank, anchor text, orphan pages (no in-crawl inlinks, excluding the homepage), and link depth. Those are features on pages the crawl actually saw. They are not a substitute for a backlink index.

`python -m aeo.ranksim graph-eval` compares leave-one-query-out pairwise accuracy without vs. with link-graph features on the same stored corpus. If the features do not vary, the command says a delta is not evidence.

## 4. Did this change beat that competitor

A pre-publish check asks a pairwise question: after the edit, does our page outscore competitor Y on the stored set. Scoring that question against reality needs a real before and after Google observation (the URL, the competitor URL, and whether Google then ranked us above them). The demo rescores the draft and will not invent the Google outcome. See `docs/CATEGORY_WEB_AND_DATA_PLAN.md` and `GROK_BOT_INSTRUCTIONS.md` for the fast historical + rolling edit-outcome capture plan and full Category Web roadmap.

## 5. Calibrated confidence

The ranker always emits a score. Calibrated confidence splits held-out pairs by score gap: pairs whose gap clears the calibrated threshold are marked `CLEARER`, while smaller gaps stay `UNSURE`, and every page still says `PREDICTED`. Until the labeled set is large and multi-niche, most checks should land on `UNSURE`.

## LLM relevance

An optional judge can score how well a page satisfies the query and add `llm_relevance` for a second held-out run. It runs only with `OPENROUTER_API_KEY`, `OPENAI_API_KEY`, or `ANTHROPIC_API_KEY`. Without a key, no judge scores are created and no accuracy delta is reported.

## What is needed to scale accuracy

1. `DATAFORSEO_LOGIN` / `DATAFORSEO_PASSWORD` (or `SERPER_API_KEY` / `SERPAPI_KEY`) to collect 300+ real Google top 10s across multiple niches.
2. Real search-volume-verified keyword panels discovered from overlapping organic competitors (see `GROK_BOT_INSTRUCTIONS.md`).
3. Repeated snapshots of the same queries on later days, for the noise ceiling and rolling edit detection.
4. `OPENROUTER_API_KEY`, `OPENAI_API_KEY`, or `ANTHROPIC_API_KEY` for the judge, rewrite loop, and LLM explanations instead of the stub.
5. Saved HTML (or archive fallback) for URLs that return 403 or block the crawler; missing rows stay uncovered and nothing is invented for them.
