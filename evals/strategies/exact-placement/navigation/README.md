# Can a known destination predict the first organic result?

A domain named by the query and corroborated by an earlier, independent click archive was the first recorded Google organic result in **46 of 50 cases (92.0%)**. The query-level Wilson 95% interval was **81.2–96.8%**. Forty-nine distinct sites were represented. The rule applied to 50 of 372 labeled navigational queries (13.4%) and 50 of all 2,464 queries (2.03%) in the evaluation fold. Its use case is recognizing an established destination a new entrant is likely to have trouble displacing.

## What was predicted

Before reading outcomes, we fixed the query-family split, identity rules, comparison slots and named rivals in `NAV_DESIGN.md`. A confirmed domain explicitly typed by a user accounted for 39 hits in 40 cases. Exact brand-stem agreement accounted for 7 in 10. These are site-level predictions. Any page on the predicted site can satisfy the call. When the query contained a path, comparing the actual URL gave a much different result: 1 of 15 explicitly typed non-root paths matched the first result exactly in the broader literal-domain group. Query parameters are retained in exact-URL checking.

The historical-click plurality baseline called 41 of the 50 primary cases and got 39 right. It abstained on the other nine. A different baseline that always predicted the known target at slot two got 0 of 50. Without the historical corroboration requirement, typing a domain gave 51 of 81 site-level rank-one hits (63.0%). These comparisons show why an already-established identity relationship matters. The 90% point estimate does not establish 90% population accuracy, general brand-query performance, pre-index accuracy, or a day-90 rank for a new site.

## Ground truth, rivals and coverage

The later archive supplies a separate `links_serp` list for each query. We use the authors' ordered ordinary Google result list and score its first URL. The authors' `Popular_sources.ipynb` uses index zero for the top domain and `ndcg_RBO_calculations.ipynb` uses the link order for rank comparisons. AI Overview and Gemini lists are separate fields and never enter the benchmark. A nonempty list establishes its first recorded result. It does not guarantee that the researchers captured everything a personalized Google screen showed. [Dataset](https://github.com/rag24/AIO/tree/58f57d7db8c932bc67dcd9b94474db3223d65452) · [Source authors' analysis](https://github.com/rag24/AIO/blob/58f57d7db8c932bc67dcd9b94474db3223d65452/scripts/Popular_sources.ipynb)

All 50 primary queries had an organic list. A missing list would count as unmeasured and is reported separately. Seventeen displayed ten URLs; 16 of those 17 predictions were correct (95% Wilson interval 73.0–99.0%). In the full 50, one target landed ninth and three were absent from the captured list. Absence counts as a first-place miss. There were 178 wins in 204 comparisons with other distinct domains displayed (87.3%). Among the five independently named rival domains, 31 of 32 comparisons were correct: Facebook 13/14, LinkedIn 4/4, Wikipedia 7/7, YouTube 7/7. Instagram did not appear in any eligible comparison. Multiple rivals from one query share evidence. These are observed order relations, which do not identify whether an incumbent was displaced by a site launch. `primary_outcomes.csv` lists every primary case, including the four misses and the domains above its target.

## Reproduce

Use Python 3.11 or later. The replay was verified on Python 3.12 with NumPy 2.3.5 and SciPy 1.17.0. These are the only third-party dependencies. `download_inputs.py` fetches immutable releases into the requested directory, validates SHA-256 hashes and skips already-verified files. The larger Microsoft input is about 330 MB compressed and is streamed during analysis. Research-use data and queries are subject to the terms of their publishers. The raw source files are not bundled. [Microsoft ORCAS (2020)](https://microsoft.github.io/msmarco/ORCAS.html)

```sh
python -m pip install numpy==2.3.5 scipy==1.17.0
python download_inputs.py inputs --supplement
python official.py inputs --audit replay_outcomes.csv > replay.json
python coupon.py inputs > coupon_replay.json
```

`nav_result.json` and `coupon_result.json` contain the original measurements and design hashes. Historical click records associate a prior query with a URL. They do not report counts of users clicking an official site or verify legal ownership. Sites are grouped by lowercased domain using a documented-in-code set of common two-label public suffixes; `www` and subdomains are folded. The exact-host check in the results avoids that grouping for literal queries. All ten URLs on the archive's longest boards were retained. No model or weights were selected by scoring these cases.

## Commercial transfer check

A separate source has 500 commercial coupon-search rows containing 488 distinct seeds. A literal domain or a matching Bing candidate nominated 125 target sites across queries, all with ten Google positions. Predicting the brand site first succeeded in **83/125 (66.4%, 95% Wilson interval 57.7–74.1%)**. This illustrates the difference between searching for a known destination and searching for an offer from it. `COUPON_DESIGN.md` records the independent, fixed rule. [Commercial search archive](https://huggingface.co/datasets/goker/comp-serp-data/tree/6816c8512b00ed650a1a59c9eafb2e75384740b5)
