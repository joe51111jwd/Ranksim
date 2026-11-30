# Does the offline page score predict Google top-ten membership?

## Fixed design

This external cross-sectional experiment uses the SearchStudies 2025 German trending-query archive. The design was written after checking the source schema and completion counts, before fitting a model or scoring outcomes. SearchStudies collected the three engines in May and June 2025. Get the [pinned CSV](https://huggingface.co/datasets/searchstudies/SEO-Data-Dive-Data-Challenge-2025/blob/3d29a9ac202c7e411b8a812e2574b6bc9bec5643/RAT_Search_Results_Trends_SEO_2025.csv). Its SHA-256 is checked by the script. The archive is credited to SearchStudies and distributed under CC BY-SA 4.0. The raw data are not redistributed here.

Use only queries with one URL at every position 1–10 in all three engines during a window of at most 24 hours. Candidates are sites returned at positions 1–10 by Bing or DuckDuckGo. The outcome is whether any URL of that site occupied one of the ten Google slots. Google-only sites cannot enter this universe. Group sites with the production `site_key` heuristic. Deduplicate candidate URLs, score their own HTML title and meta description from the non-Google rows, then keep the highest scorable page for each query and site. The archive's `h1` column contains counts. HTML headings and body text are unavailable here. Result titles, snippets, source engine, list positions, identifiers, target history and other sites' rankings supply no predictive input. Use RankSim's `score_contents` with its deterministic offline lexical backend and `value_from='page'`. A query/site with no usable native content or no scorable terms is unscored and counted.

Train a logistic calibration of the one native content score (standardized on training cases, L2, C=1, no tuning). Compare with the training prevalence on the identical test cases. Split normalized query and site keys independently by salted SHA-256 modulo three. A test row needs both hashes congruent to zero. A training row needs both nonzero. Exclude the crossed cells. This ensures a site's membership on other searches cannot enter its test prediction. Freeze this single model and split. Report average per-case Brier loss as primary, with intervals on paired gains resampling either queries or sites separately (2,000 draws, seed 20261130). Report log loss, ROC AUC, average precision, a five-bin calibration table and completeness. Publish positive, negative and null results alike.

This tests whether content discriminates established independently selected candidate sites that Google returns for the same search. It tests no future horizon or new-domain launch. Search-engine selection is strong: every candidate already appeared in a different engine, Google-only winners are excluded, and archive captures may postdate the rank. A positive result alone cannot establish an upload-time probability of being indexed or ranking at day 90. No result from this calibration is imported into the production forecaster. The release is German and the lexical backend was originally designed for English.

Run from the checkout after installing `.[dev]`:

```sh
PYTHONPATH=src python evals/preindex_candidates/benchmark.py /path/to/RAT_Search_Results_Trends_SEO_2025.csv
```

## English news comparison

A second archive supplied real publisher heading and body relevance features and candidate sites retrieved by Brave. Among 1,491 held-out site-query cases, adding those features to a competitor-popularity baseline raised AUC from 0.513 to 0.615 and reduced Brier loss from 0.1983 to 0.1939. The interval for the Brier gain across sites included zero. These are established publisher sites, and the archive's semantic model differs from the product's optional model. [Study design and source data](SEMANTIC_DESIGN.md) · [Results](semantic_result.json) · [Replay](semantic_news.py)
