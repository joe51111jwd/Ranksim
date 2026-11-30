# RankSim strategy catalog

This directory collects ranking strategies, experiments and their evidence. The [searchable catalog](catalog.csv) gives each entry a question, output, evidence type, result, limitation and source. Entries range from observed results to untested ideas. Inclusion records what is known about a strategy.

## Exact landing position before launch

The [exact-position research](../../evals/strategies/exact-placement/README.md) grades genuinely prepublication SmartCrew calls, traces which competitors occupied the predicted slots and tests alternate methods on independent Google archives. It includes coverage, entrants, misses, named exits and the denominator behind the 90% results for established navigational targets and stable incumbents.

## Reading a competitor board

For one query, date, location and device, the **observed board** lists the organic results in Google's order. Each row identifies a page and its site. A tracked competitor can hold several rows. A site comparison uses that site's best returned position. In a complete top-ten reading, a missing rival is outside those ten and its exact rank is unknown. An incomplete reading leaves its status unknown.

A **forecast board** needs to anticipate *which pages will be in the result* and *their order*. The candidate pool can include earlier and deeper results, named competitors and the client's draft. A dated forecast freezes that pool and the scores before the next Google reading. Sorting the candidates on the same scale gives a consistent mock order. The board can then show each rival above or below the client, or mark the comparison unresolved when evidence is insufficient. An entrant missed by the forecast counts against coverage. A draft inserted into a fixed list is a different question from a forecast in which any rival can move. [Candidate sources](../INDEX.md) · [Archived SmartCrew board with both sides of the client](competitor-board.md)

## What has worked so far

- **Ordering familiar pages.** On the November 9 to 11 blind comparison, carrying forward the latest order correctly ranked 625 of 724 returning URL pairs (86.3%). LambdaMART ranked 508 of 724 correctly (70.2%). The comparison covered 55.1% of the eventual pairs. There were 88 unpredicted entries among the 296 observed result rows. This is why a board needs both ordering accuracy and coverage. [Frozen forecast and results](../../evals/forward-2026-11-11/report.md)
- **Ordering a supplied field.** When the scorer was given the URLs that eventually appeared, a frozen combination of signals correctly ordered 2,008 of 2,673 pairs across the Nov 13 and 16 outcomes (75.1%). This tests ordering conditional on knowing the field. A full advance forecast also has to find the field. [Two-window evaluation on the separate experiment branch](https://github.com/joe51111jwd/Ranksim/blob/cfbe1639fa9404a92adff24214997b670fd61e33/evals/forward-2026-11-16/report.md)
- **Estimating whether a site will enter.** Recent activity on other searches gave a small next-week gain in an external historical test. Its target was the appearance of an established host. It produced no head-to-head ordering. The new-site prototype tests a related top-50 probability using registered launch queries. Its commercial day-90 performance remains open. [Research notes](research-notes.md) · [Code, data sources and test results](../../evals/strategies/peer_visibility/README.md)

## How to interpret the tests

The November 30 reproduction matched all five archived outputs byte for byte: the public-data forecast, its post-hoc sensitivity check, the two overlap summaries and the synthetic power simulation. The seven prototype tests exercise the input and scoring rules. The separate offline forecast demo at `29a7cf8` recorded and graded 90 synthetic forecasts for three sites and 18 searches across the five stages. These checks establish reproducibility and software behavior. New-site forecast accuracy and exact competitive order require separate observed outcomes. [Forecast demo and runbook](../plan/RUNBOOK.md)
