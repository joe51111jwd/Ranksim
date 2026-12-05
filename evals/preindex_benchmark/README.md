# Ordering a submitted page among observed flight results

The experimental ranker put the correct page first on **61.33%** of scorable target–rival pairs, up from **53.07%** with RankSim's lexical BM25F scorer. Both saw the same publisher content. The gain was 8.26 percentage points, with a 95% query-bootstrap interval of 5.52 to 10.95 points. The model and evaluation rules were fixed before this experiment scored the test rows. [Design](DESIGN.md) · [Measured results](results.json)

## What was held out

The CC0 archive contains Google's Custom Search top tens for 200 flight searches in the US and UK on March 1, 2020. The publisher scraped each landing page ten days later. We held 79 entire searches out of training in both countries. Each test target was scored with a model trained without its domain family, including other subdomains and common country versions of the same name. Competitors could appear on other training queries. Inputs were limited to publisher title, H1, description, body and URL. No target rank history, Google-generated text or domain identifiers entered the model. [Public archive](https://www.kaggle.com/datasets/eliasdabbas/flights-serps-and-landing-pages) · [Source loader](../../src/aeo/ranksim/forecast/content_eval.py)

A target had to appear in the original top ten to be included. The experiment therefore measures how well the model orders two already-returned results. It has no records of unsuccessful entrants, their launch dates, or the unseen pages competing for entry. Later page captures and the single flight niche further limit transfer to unpublished websites.

## Conditional rival ordering

| Measure | Lexical BM25F | Learned content score |
| --- | ---: | ---: |
| Correct on all scorable target–rival decisions | 53.07% | 61.33% |
| Correct on the candidate's predeclared high-score-gap slice | 53.48% | 68.27% |
| Mean absolute insertion error, in positions | 3.00 | 2.68 |
| Insertions within one position | 31.13% | 33.80% |

There were **13,618 scorable directed decisions out of 13,776 eligible** across 158 country/query boards. Each comparison asks if the held-out target beats a rival from another domain family. Reversing the roles can test a different held-out target. Across 1,580 target rows, 1,571 could be compared and 1,492 had every cross-family rival scorable. Confidence intervals cluster on the query, so the same query remains together across countries. A second bootstrap clusters on target family. The latter put the gain at 6.02 to 11.10 points. Each interval accounts for one grouping.

The predeclared model-score threshold of 0.75 or 0.25 selected **3,394 pairs**, 24.64% of all eligible comparisons. Correct calls reached 68.27%, with a 95% query-bootstrap interval of 65.33% to 70.90%. The empirical success rate falls below 75%. For insertion, always choosing the middle of the scorable field gave a lower mean absolute error of **2.41 positions**. That result supports keeping the fitted model an experimental comparator.

## End-to-end product check

The production entry point received a target and the remaining real competitors, with the target's site removed and rival positions renumbered to hide the insertion gap. The archive supplies extracted publisher fields. We wrapped those fields in HTML for the same upload and extraction code used by the application. This test had the offline BM25F backend. [Product replay](product_check.py) · [Per-board outputs](product_results.json)

On the 12 predetermined boards the product made **86 of 106** possible rival comparisons and got **42 of 86 correct** (48.84%). It placed nine targets, put one below the observed competitors and abstained on two. Seven boards gave a single slot, with a mean absolute error of 3.29 positions. Ten boards gave a conditional range, and one contained the target's actual slot. Those bounds reflect ties and missing rival content. This small replay does not estimate future-rank coverage. The 61.33% above belongs to the experimental ranker.

## Separate evidence on candidate entry

A companion experiment selected candidate sites from Bing and DuckDuckGo and tested whether they were also in Google's top ten. It used 793 held-out query/site cases with 249 positives. The native-title/meta score had a Brier loss of 0.227114 versus 0.227084 for the training-prevalence baseline. It showed no improvement in this archive. [Candidate-membership experiment](../preindex_candidates/README.md) · [Structured index](../preindex_strategies.json)

## Reproduction and inference

Install the project's development dependencies and run the commands below from the repository root. Pass the single-file Kaggle zip to each script. Its SHA-256 is `0d00327448683a4b14db327015f1d62f985bc35f8419b63f63737d58cb105a4d`. The dataset and individual pages are available from the publisher. The benchmark requires no provider key, live crawl, or RankSim held-out labels.

```sh
python -m aeo.ranksim.forecast.content_eval download-flights
python evals/preindex_benchmark/benchmark.py /path/to/flights_serp_scrape.csv.zip
python evals/preindex_benchmark/product_check.py /path/to/flights_serp_scrape.csv.zip
python evals/preindex_benchmark/fit_flights.py /path/to/flights_serp_scrape.csv.zip --out /tmp/flight_weights.json
```

For independent inference, pass the five stored model folds, a query and two `PublisherPage` objects to `target_preference`. The target's domain family determines which fold to use. A value above 0.5 favors the target, and unavailable text or a same-family comparison yields no call. Model parameters were estimated solely from training queries with that target family fold excluded. The preference applies to conditional ordering in the archived flights setting. [Inference function](../../src/aeo/ranksim/preindex_flights.py) · [Training-only weights](flight_weights.json)
