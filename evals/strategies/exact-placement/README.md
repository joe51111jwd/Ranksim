# Can RankSim predict the exact Google slot of a site before launch?

**There is no validated 90% exact-slot result for an unpublished site.** The most relevant evidence is the original SmartCrew ledger. Four target queries for previously unpublished pages had usable early observations. RankSim called entry for all four and got none of their exact positions right. On the first reading only one entered the top ten. This early result concerns four pages on a single established domain and covers four of 16 planned query/URL pairs. [Measured launches](smartcrew/README.md)

## A real competitor board

For **trimble viewpoint alternative**, RankSim froze **#4** before release. Google returned the new page at **#6, #10 and #7** on November 19. In the first reading, the relevant slice was as follows.

| Observed organic rank | Site |
|---:|---|
| 4 | Reddit |
| 5 | Software Advice |
| 6 | SmartCrew |
| 7 | Capterra |

Across the four queries and three readings, even the best fixed answer chosen in hindsight for each query could match only 9/12 observations, counting OUT10. This is a local check on what one number can represent.

Software Advice had previously occupied #6 and moved up to #5. Projul, the former #10, stayed #10. Treating the new page as an insertion that automatically shifts every lower result would predict the wrong exit. The data establishes who ended up above and below SmartCrew. Proving that SmartCrew caused a particular exit would require a credible comparison with what would have happened without its launch. [Exact URLs and early observations](smartcrew/results.json)

![Four prepublication forecasts and all ten rivals in three readings of the Trimble Viewpoint query](smartcrew/landings.png)

## What the experiments found

| Method and task | Result | Where it applies |
|---|---|---|
| Use a known organization's name, typed domain and historical independent click evidence to predict the #1 site | 46/50 correct, 92%. The 95% Wilson interval runs from 81.2% to 96.8%. The rule qualified 50 of 2,464 reserved queries. | Established, identifiable destinations. It identifies a strong incumbent on some brand searches. It cannot supply click history for a brand-new domain. [Study](navigation/README.md) |
| Use unanimous ranks across independent groups of browser agents | 298/320 held-out readings correct, 93.1%. Only 40/120 incumbent targets qualified. Calling all targets gave 646/960, 67.3%. | Same-session repeatability across six searches for two topics. This measures how firmly known competitors held their slots. [Study](repeatability/README.md) |
| Use other cities' Google results to anticipate local entry, exact rank and the leaving URL the next evening | The candidate pool covered 154/168 actual locally new URLs. Given a nominated URL actually entered, the rank rule hit 122/154. When the rule also had to call entry, it correctly called the slot on 70/168. On the 82 boards with one locally new replacement, it named the entrant, slot and departure on 41/82. | The target URL had appeared elsewhere. Always predicting outside the top five scored 97.8% overall while finding zero entrants. [Forward study](geographic-transfer/README.md) |
| Use the observed competitors' order, URL features and domain/query matches to place a hidden site | The structural score got 17/227 exact slots (7.5%). Always choosing the training-set modal slot got 29/227 (12.8%). It named the immediate next rival correctly on 15/195 calls. | Held-out query families and domains in recorded Google lists. Already-present pages and the identities of their remaining rivals were supplied. [Insertion study](slate/README.md) |
| Compare the final proposed SmartCrew pages with their original target queries | The final report selected one of the two new URLs on two queries. Neither appeared in the top ten of either later reading. | The original model reported positions among a supplied set of competitors and drafts. Those numbers did not constitute absolute Google-slot forecasts. [October launch audit](pr8/README.md) |
| Inspect independently recorded new-domain contests | A two-team contest identified both competing sites and its one target query before launch. Larger contest leaderboards allow some rank comparisons but omit unranked entrants. | A two-site finish can verify a winner. A top-contestants-only scoreboard cannot measure accuracy across everyone who entered. [Contest evidence](contests/README.md) |

Several experiments here used different subsets of a source. The navigation and insertion tests used disjoint query-family halves of the SIGIR archive. Repeated observations from one site, search or URL are correlated. Combining all rows into one percentage would hide these differences. Runnable code, inputs, selection rules, method-specific baselines and result files accompany the studies. Except where an earlier commit is identified, a protocol fixed in the research workspace is a retrospective design record without an independent publication timestamp.

## What an upload can support

A useful exact-placement model must first decide whether the submitted URL enters the measured depth. For an in-field position `r`, its probability is the probability of entry multiplied by the probability of `r` given entry. The competitor forecast also needs to allow existing pages to move relative to each other and other new pages to enter. Finding the most likely slot among ten known survivors solves only part of the problem.

**A competitor signal available before a site launches.** On the 82 boards with one locally new replacement, choosing the incumbent with the lowest top-five presence in other cities correctly named the exit on **69/82 (84.1%)**. Always choosing the current #5 got **56/82 (68.3%)**. This rule uses only the competitors' earlier visibility. The paired 15.9-point gain had a resampled interval from 0.0 to 31.6 points across queries. Anticipating which URL enters and its exact position remained harder. [Exit comparison](geographic-transfer/exit_uncertainty.json)

The evidence supports using historical observations to identify stable incumbents and, for URLs already visible in another market, to propose contenders and likely positions. The remaining research question is whether the entry signal can be learned **from comparable earlier launches** using only information available at upload: the proposed page, its host at that date and the current competing pages. A new site cannot contribute its own later search history. The structural test above found no exact-slot gain from the tested URL and competitor features alone.

For a 90% claim, freeze the exact URL (or separately, the best URL for a site), target searches, market, device, result type, depth and horizon before publication. Record one slot or outside and the named rivals expected to be passed, including the expected departure. Score every eligible submission, report missing readings and abstentions, and publish exact accuracy **among entrants**, entry precision and recall, and the joint entrant/slot/exit result. Measuring day 7, day 28 or day 90, and measuring one reading or a consensus, answers different questions. RankSim already has a launch scoreboard with dated freezes. The public evidence here does not establish that the 90% launch target is attainable. [Scoreboard and original marker status](../../../docs/plan/STATUS.md)


## Availability of real launch outcomes

The SmartCrew ledger specifies Nov 25, Dec 2 and Dec 16 for the scheduled grades. An original Nov 25 organic result set for those queries was unavailable in the sources inspected. As of November 30, the two December checkpoints are future outcomes. A later search cannot reconstruct the missing November reading.

A separate owner-published Search Console archive contains 763 daily query/URL rows. Its 15 logged article publications are later and on other hosts, with zero matching URL observations. The ranking-history file contains eight Bing rows. Search Console reports average positions over impressions, and this archive supplies no exact Google position for these launches. [Owner's pinned data](https://github.com/thanhnt1910/gsc-data/tree/205f3de4146839b6ba724b6f77ed4ae8b32732b5/data) · [Rank-tracker definition](https://github.com/thanhnt1910/gsc-data/blob/205f3de4146839b6ba724b6f77ed4ae8b32732b5/scripts/rank_tracker.py) · [Search Console position definition](https://support.google.com/webmasters/answer/7042828)
