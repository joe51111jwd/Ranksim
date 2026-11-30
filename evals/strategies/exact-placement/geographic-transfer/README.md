# Which URL enters, where does it land, and which URL leaves?

On the next evening's Google organic results, the geographic peer baseline named the incoming URL, its exact position and the outgoing URL on **41 of 82** top-five boards with exactly one locally new replacement. The fitted challenger got **39 of 82**. These are observed swaps. The incoming page could have been published or indexed long before this test. [Frozen design](DESIGN.md) · [Results](result.json)

## Future outcome and candidate coverage

We trained on July 10–11, 2022 to forecast July 12. We then used July 15–16 to forecast July 17. The source was Wellesley Cred Lab's organic Google archive for searches following the US Supreme Court's Dobbs decision. We selected a deterministic tenth of the queries. Before opening the test outcome for scoring, we wrote and hashed the forecasts. These dates lie after the public-source excerpt used for an earlier RankSim reader-repeatability check. We used no RankSim outcome file. [Dataverse source](https://doi.org/10.7910/DVN/YFAH9X)

A URL could be nominated for a target city only if it appeared in a separate donor city's last top five for that same query and was missing from **all recorded organic positions** in both earlier local observations. Cities had disjoint donor/target assignments throughout. Each eligible list recorded a single, distinct URL at each of positions 1–5. The future outcome was the exact next-evening local organic position 1–5, or outside that field.

Of **3,447** eligible local boards, **3,444** had a complete outcome. They spanned 175 queries and 20 target locations. There were 6,994 pre-outcome nominee cases and **6,990** with an outcome, on 92 queries. Only **154** nominee cases entered and 6,836 stayed outside. Among **168** actual locally new top-five URL/query/city appearances, the donor nomination pool covered **154 (91.67%)**. Those 154 appearances represented 59 distinct URLs, 74 distinct query/URL combinations and 53 queries. The training transition provided 9,260 graded candidates with 265 appearances. [Coverage and concentration](concentration.json)

## Predicting whether a URL enters and where

| Method | Six-state exact, including outside | Entry Brier loss | Entry average precision | Correct entry calls / calls at probability ≥0.5 | Exact slot if entry is given |
| --- | ---: | ---: | ---: | ---: | ---: |
| Always outside | 97.80% | 0.02203 | 0.0220 | 0/0 | n/a |
| Training state frequencies | 97.80% | 0.02160 | 0.0220 | 0/0 | 44/154 |
| Latest donor-city slot frequencies | 96.98% | 0.08505 | 0.4691 | 98/350 | 122/154 |
| Two-day multinomial challenger | 96.95% | 0.02243 | 0.4378 | 89/221 | 111/154 |

The last column chooses among positions 1–5 for each already-identified, actually entering, nominated URL. The raw geographic rule found the exact slot for **122/154 (79.22%)** under that condition. If all 14 un-nominated entrants count as misses, that figure becomes **122/168 (72.62%)**. A live forecast must also decide whether an entry happens. When the raw geographic rule had to choose from all six states, including outside, it picked the exact entering slot for **70/154** nominees that entered, or **70/168** all actual local entrants. Its probability-of-entry threshold of 0.5 produced just **28.0% precision** and **63.6% recall** among nominated entrants.

The challenger improved the donor rule's probability calibration, but its Brier loss was worse than the constant training baseline by 0.00083. The 95% query-bootstrap interval for challenger improvement over this baseline was −0.00824 to +0.00656. Those intervals group cities sharing a query; they cannot capture uncertainty across future outcome dates from one test transition.

## Naming the incoming and outgoing pages

The same locally unseen eligibility rule and donor nomination pool apply here. A stricter denominator asks about a *board*, rather than a nominated URL. Of 3,444 graded boards, 268 had exactly one incoming and one outgoing top-five URL. **82** had an incoming URL absent everywhere in both earlier local readings. The nomination pool contained the true newcomer on **75/82** and at least one candidate on 80/82.

| Question, conditional on a single locally new replacement | Previous evening's geographic rule | Two-day challenger |
| --- | ---: | ---: |
| Correct incoming URL | 66/82 | 62/82 |
| Correct incoming URL and its exact position | 48/82 | 44/82 |
| Correct incoming URL, position and outgoing URL | **41/82** | **39/82** |
| All three, among the 75 cases where the true URL was nominated | 41/75 | 39/75 |

Each method nominated its most likely incoming URL before the outcome. Both selected the incumbent with lowest donor-city top-five presence to leave, breaking ties towards the worse original rank. That outgoing choice was right on **69/82**, versus **56/82** for guessing that fifth place would leave. Neither method had advance knowledge that these 82 boards would experience exactly one locally new replacement. Always retaining yesterday's order was already exactly correct on **2,959/3,444 (85.92%)** of all full boards, and preserved the exact URL set on **3,105/3,444 (90.16%)**. The experiment did not measure a universal 50% exact-board success rate.

These are results for already discoverable URLs in other locations during one US news event, at a one-evening horizon. The archive contains no pre-publication page snapshots or failed launches of globally unseen URLs. A substitution in an observed list is descriptive and cannot identify which edit caused an incumbent to leave.

## Reproduce

Python 3.12, NumPy 2.3.5, scikit-learn 1.8.0, SciPy 1.17.0, HTTPX 0.28.1 and threadpoolctl 3.6.0 were used. The downloader uses only the six original Dataverse CSVs, about 612 MiB total. It verifies the publisher's original-file MD5 and the independently recorded SHA-256. Dataverse's default converted TSV representation has different byte-level digests; its forecasts and aggregate results matched the verified original CSV run. [Source IDs, download URLs and digests](verified_files.json)

From this directory in an environment with the dependencies installed:

```sh
export RANKSIM_FORWARD_DATA_DIR=/tmp/ranksim-forward-reproduction
python download.py
python forward.py
python concentration.py
```

The scripts write predictions and results under the chosen directory, keeping analysis files separate from the source data. `forward.py` first opens the training observations and labels, then the earlier test observations. It saves the fixed candidate forecasts before opening the test outcomes for grading. The original run's deterministic compressed prediction ledger had SHA-256 `06a32f4d7d8c3089411a1b6544c63d788a79682a536e9347fb2a5773fcc86f4c`. The design SHA-256 is `96dacec9ca3c0d7d9acbcea9565eb56228d36725aabceafbe6598fc1824bdf72`. [Frozen forecast runner](forward.py) · [Post-hoc concentration counts](concentration.py)

## How much did the outgoing-rival rule help?

On the prespecified 82 boards with a single locally new replacement, the peer rule alone was correct 20 times and the fifth-place rule alone was correct seven times. Across 42 queries and 15 target locations, the paired gain was 15.9 percentage points. A post-hoc 2,000-draw percentile interval was 0.0 to 31.6 points when resampling whole queries and 6.9 to 28.3 points when resampling whole target locations. These intervals assess different sources of dependence for one evening's results. The rule needs no past observation of the new site to nominate a vulnerable rival. [Diagnostic](exit_uncertainty.json)

After running the steps above, `python exit_uncertainty.py` reads the saved pre-outcome forecasts, verifies their checksum and reports both intervals.
