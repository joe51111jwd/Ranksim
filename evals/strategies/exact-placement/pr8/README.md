# Two new SmartCrew landing pages in PR8

On October 29 RankSim scored six proposed pages for 16 queries on an established domain. Two URLs were new. On October 30 at 16:32:17 UTC the site merged PR8. The frozen report explicitly defines a rank as a position among crawled search results after inserting the proposed pages. Its comparison table prints the best-scoring SmartCrew URL in that candidate set. The report contains neither an absolute Google position forecast nor a probability of entering the organic top ten. The join below describes subsequent exact-URL appearances. It does not measure accuracy at forecasting an absolute Google slot.

| Archived statement | Nov 6, near +7 days | Nov 13, near +14 days |
|---|---:|---:|
| Final v3, all 16 selected URLs, including existing pages | 0/16 | 3/16 |
| Final v3, the two selections of a new URL | 0/2 | 0/2 |
| Earlier revision, both proposed URLs across all 16 queries | 1/32 | 2/32 |

Final v3 selected the heavy-civil landing page for “best heavy civil construction software” (2 of 13 candidates) and “hcss heavybid alternative” (2 of 11). Both captures supplied ten organic slots on both queries. The dirt-work landing page had no selected row in v3. Other URLs from the domain appeared on one of the two queries at +7 and both at +14.

The earlier file has one row per proposed page per query. For “best all-in-one dirtworks software,” the earlier dirt-work candidate was 6 of 13 and appeared at Google position 4 near +7. Near +14 the heavy-civil candidate appeared at Google position 10 for “heavy civil field management software” (earlier candidate slot 8 of 15) and position 7 for “best all in one heavy civil software” (earlier candidate slot 10 of 14). The earlier file used a different revision of both proposed pages.

Both pulls used US English organic results with 10 requested results. Near +7, twelve of the 16 queries returned ten organic results and four returned nine. All 16 returned ten near +14. The observation clocks were November 6 at 22:13–22:14 Eastern and November 13 at 15:45–15:46 Eastern. Absence means the URL did not appear in the returned slots. Its deeper position is unknown. Exact URL matching folds scheme, host prefix and trailing slash. The CSV keeps the best position for any SmartCrew URL in a separate column.

Changes to the page copy and a URL consolidation complicate the attribution of these results to the original draft. The public archive identifies which URL was returned. It does not record the version Google had crawled.

## Reproduce using the public RankSim archive

```sh
python grade_pr8.py /path/to/Ranksim /tmp/pr8-join
```

The script uses Python's standard library and Git. Its pinned RankSim commit is `29a7cf84a7240d3f6472408c77482f628c7f7ce8`. It reads the historical statements and observed captures directly from Git. It outputs every selected v3 row and each earlier new-URL row, with missingness and capture depth, to `rows.csv`. Counts go to `summary.json`.

- [Final v3 comparison](https://github.com/joe51111jwd/Ranksim/blob/e88884be2ee9cdd3695f85ade3b7726dce666e90/smartcrew/pr8-v3-compare.txt)
- [Earlier complete URL-level rows and definition of the candidate set](https://github.com/joe51111jwd/Ranksim/blob/e88884be2ee9cdd3695f85ade3b7726dce666e90/smartcrew/pr8-predicted.txt)
- [Historical source defining the highest-scoring SmartCrew URL](https://github.com/joe51111jwd/Ranksim/blob/e88884be2ee9cdd3695f85ade3b7726dce666e90/src/aeo/ranksim/whatif.py#L393)
- [November 6 search results](https://github.com/joe51111jwd/Ranksim/blob/29a7cf84a7240d3f6472408c77482f628c7f7ce8/evals/forward-2026-11-09/baseline_serp.csv)
- [November 13 search results](https://github.com/joe51111jwd/Ranksim/blob/29a7cf84a7240d3f6472408c77482f628c7f7ce8/evals/forward-2026-11-13/outcome_serp.csv)
