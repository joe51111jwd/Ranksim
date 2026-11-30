# What happened to four previously unpublished SmartCrew pages?

RankSim froze 16 URL/query predictions for four new comparison pages on November 17, before their November 18 release on the established SmartCrew domain. The ledger records the same submitted text hash for each page at release. Its separate merge-time forecast was recorded after publication. The table below uses the original prepublication predictions. The archive does not establish which version Google crawled before each observation. All results here are organic URL positions in the archived US English captures. [Frozen predictions and release record](../../../draft-ledger/smartcrew-pr41.md) · [Original search captures](../../../claude/serp/2026-11-19)

Four of the 16 target queries had a usable November 19 observation. Each had three complete, separately timed Google top tens. The first pull is the primary early check. The other two show how the answer changed on the same day. OUT10 means the URL was absent from a complete top ten. Its position beyond ten is unknown.

| Target query | Frozen position | Pull A | Pull B | Pull C |
|---|---:|---:|---:|---:|
| workyard alternative | 7 | OUT10 | OUT10 | OUT10 |
| agtek alternative | 5 | OUT10 | 7 | OUT10 |
| trimble viewpoint alternative | 4 | 6 | 10 | 7 |
| assignar alternative | 4 | OUT10 | OUT10 | OUT10 |

The frozen model called entry for all four measured queries. In pull A, one entered, three did not, and none matched the predicted slot or frozen range. Always predicting OUT10 would have scored 3/4 and missed the sole entrant. Each repeat also gave zero exact matches. These are four query/URL cases on one domain. Twelve planned targets have unknown outcomes that day. The ledger names Nov 25, Dec 2 and Dec 16 for its scheduled grades. There is no original Nov 25 day +7 reading in the available evidence. The Nov 19 observation measures early visibility. [All rows, missing outcomes and occupied slots](results.json) · [Rules recorded before the join](DESIGN.md)

Even with hindsight, choosing one fixed answer for each of these four URL/query pairs could match at most **9 of their 12 recorded observations (75%)**, allowing OUT10 as an answer. Workyard and Assignar each had three identical readings, Agtek had two, and Trimble had three different positions. This is a descriptive maximum for these observations only. A forecast for a prespecified single reading or a consensus of readings would have its own target.

## Which competitors moved?

For **trimble viewpoint alternative**, RankSim predicted #4. Reddit actually held #4 in pull A, Software Advice #5, SmartCrew #6 and Capterra #7. Software Advice appears at #6 in the partial November 16 record. It rose to #5 even as SmartCrew entered at #6. A simple insertion at the predicted #4 would have pushed the prior #10, Projul, out of the top ten. Projul actually remained #10. The recorded Trimble product URL had been #1 and was outside the later top ten. These before/after observations identify movement. Attributing a specific competitor's loss to the launch would require the result that Google would have shown without it. The November 16 extract supplies only some incumbent positions. [Earlier positions](../../../claude/r2/samesite-check-design/samesite-2026-11-16_2026-11-17-pairs-by-day.csv) · [Per-pull evidence](results.json)

## Reproduce

From the repository root with RankSim installed, run the following. The script checks the recorded prediction digests and compares the first submitted source head with the later release ledger. It reads only the checked-in archives.

```sh
python evals/strategies/exact-placement/smartcrew/score.py --out /tmp/pr41-early.json
cmp /tmp/pr41-early.json evals/strategies/exact-placement/smartcrew/results.json
```

The [figure](landings.png) shows all ten observed positions on the Trimble Viewpoint query. Run `python evals/strategies/exact-placement/smartcrew/figure.py` with Matplotlib installed to reproduce it.
