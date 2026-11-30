# Search variability and cross-query visibility

Research record, November 30, 2026. Scope: historical Google observations, an external forecasting experiment, and a prototype for new-site observations. The [strategy catalog](README.md) describes how each relates to a competitor board.

## What the evidence covers

The experiment asks whether a site’s recent visibility on other searches improves its chance of appearing on a target where it has been absent. Its direct output is an entry probability. Two rivals with equal chances of entering the top 50 can still differ considerably in their chances of taking first place. A complete board also needs candidate retrieval, conditional placement, and a way to express close or unresolved comparisons.

A dataset assembled from winners can teach placement among winners. It cannot, by itself, establish how often a new site with a preselected target query wins a spot. The November 23 evaluation recorded no validated new-site cohort. Its corrected historical rerun scored 45.7% on first appearance and 60.5% after an early reading. Both are provisional results on previously opened data. [Evaluation and selection limits](../plan/STATUS.md)

## What makes a Google result move

| Source of variation | Evidence | How RankSim can distinguish it |
|---|---|---|
| Search context | Google uses location, language and device. Search history can affect some results. | Pair the same query and minute across one changed setting. Estimate the effect separately for local and national searches. |
| Index and competitor changes | Google must discover, crawl, choose a canonical and index a page before it can serve it. Other sites can enter, exit or publish while the target stands still. | Track the full organic list, exact URL and site. Save the indexed canonical and last crawl for consenting sites. |
| Ranking-system changes | Updates propagate through data centers. Google also runs live experiments. | Keep a comparison panel in the same niche and an unrelated niche. Record rollout dates and whole-list shifts. A shared move is evidence of common exposure. |
| Collection and presentation | A missing or shallow provider response is ambiguous. A news or video module can move without changing organic order. | Record provider, depth, result type, retrieval time and raw repeat identity. Grade only complete eligible organic readings. |
| Hidden signals | Court evidence documents historical query–document interactions segmented by device and location. Some inputs to Google’s ordering are outside the site owner’s view. | Treat their combined effect as uncertainty. The public output gives the displayed order and supplies no signal-by-signal attribution. |

Google’s description of contextual differences and independent geolocation experiments support measuring variation by query type. The court exhibit describes Navboost as of January 2025. It establishes a mechanism, without attributing any particular November 2026 change to it. [Google on differing results](https://support.google.com/websearch/answer/12412910?hl=en) · [How Google Search works](https://developers.google.com/search/docs/fundamentals/how-search-works) · [Controlled location study](https://personalization.ccs.neu.edu/static/pdf/location-imc15.pdf) · [Google’s live experiments](https://www.google.com/search/howsearchworks/how-search-works/rigorous-testing/) · [Nayak trial exhibit, page 1](https://www.justice.gov/atr/media/1398866/dl)

**What can be reverse engineered.** The same ordering can come from many scoring rules. Squaring every positive score preserves every order, and a top-50 list hides the order of everything underneath. Additional observations can identify which public signals predict future outcomes. Matched readings can estimate sensitivity to context. Randomized site changes can estimate how a particular edit affects a defined group of pages. These are three different claims.

## Variation in repeated readings

On November 17, RankSim pulled the same 30 US-English queries three times in roughly 76 minutes. A pull agreed with the other two about the number-one result in 75 of 90 comparisons, or 83.3% (95% interval across queries 71.1–93.3%). Within that session, 7.94% of comparable URL pairs reversed order. Pulls in the same session were correlated. Google’s global core update ran November 10–24, overlapping this collection. The overlap limits what these days establish about an ordinary week and leaves the cause of each swap unresolved. [Consensus scorecard](../../evals/experiments-2026-11-17/consensus.md) · [Within-session measurements](../../evals/claude/r2/t3-noise/notes.md) · [Google rollout record](https://status.search.google.com/incidents/WLxcJyC6jMWMfryxsKMc)

Repeat agreement also depends on the outcome being graded. If a query shows result A first on 80% of independent pulls and B first on 20%, two random pulls agree 68% of the time. Predicting A every time hits 80%. A repeatability estimate for day-90 grading depends on the actual loss used.

## Appearance overlap across search surfaces

An independent check used Wan and colleagues’ public archive of searches for US House members. For every query on adjacent observed calendar days, normalize the recorded counts to appearance shares and sum the smaller share for each matching item. Average across days within each query, then give each of the 420 queries equal weight. There were 45,243 adjacent query-day comparisons in September–December 2020. The data aggregate locations. These overlaps measure continuity of appearances, without observing an individual URL’s position. [Study](https://www.networkscienceinstitute.org/publications/searching-for-elected-officials-googles-prioritization-of-political-information) · [Versioned replication data](https://github.com/LazerLab/Google_Elected_Officials/tree/722cac8ee8cda6b7ed27f0e4156fae60f41b7b1a)

| Appearance share retained the next observed calendar day | Exact URL | Hostname | Difference |
|---|---:|---:|---:|
| All included result types | 84.02% | 91.24% | 7.22 points |
| General results only | 93.11% | 93.65% | 0.54 points |

Pooling news, social and video appearances with general results changed the interpretation. Hosts necessarily retain at least as much overlap as their component URLs. The size of that difference shrank sharply for ordinary results. The general-results row is the relevant comparison for ordinary organic search. These historical name searches establish no universal commercial-search turnover rate.

## Historical test of cross-query visibility

An exploratory test used the same public archive with a new question and a comparison fixed before scoring. For a site absent from a target search throughout the observed days of the previous week, could its activity on other searches predict its appearance the following week? Restrict the archive to general results. Eligibility required meaningful appearances on at least five other candidate-name searches during the earlier history. A positive outcome required at least 1% of the target’s recorded general-result appearances on at least two days of the following week. Each recent and outcome week needed at least four days with data. These are location-pooled appearances. [Public source data](https://github.com/LazerLab/Google_Elected_Officials/tree/722cac8ee8cda6b7ed27f0e4156fae60f41b7b1a)

Both models knew the host, target query, historical breadth, frequency, target history and data coverage. The challenger added two features from the previous week, the number of other queries where the host was visible and the proportion of previously visible other queries on which it stayed visible. Training used the eligible October 2020 forecasts (20,191 with 68 events). Testing used eight later weekly forecast dates in November and December (117,350 across 55 hosts and 420 queries, with 523 positive outcomes).

| Later-week forecast metric | History baseline | With other-query visibility |
|---|---:|---:|
| Log loss, lower is better | 0.026383 | 0.026046 |
| Average precision, higher is better | 0.05583 | 0.05927 |

The relative log-loss reduction was 1.28%, an absolute reduction of 0.000337. Log loss rewards assigning greater probability to outcomes that actually occur. It gives no credit in Google ranking positions. All eight weekly estimates favored the challenger. In a post-hoc sensitivity check, twitter.com accounted for 40.2% of the net gain. Removing it left an absolute gain of 0.000205. Only 28 of the 55 hosts improved. An interval resampling hostnames was 0.000042–0.000717. It omits uncertainty from shared calendar shocks.

![Change in next-week log loss across eight forecast weeks](weekly-log-loss.png)

The evaluation spans a US election, uses the same candidate searches across training and test, and concerns established hosts over one week. It includes no true launch dates or fixed-city positions. It supports testing whether cross-query activity transfers. Its effect size cannot be carried into RankSim’s day-90 forecast.

The [fit and outcome files](../../evals/strategies/peer_visibility/analogue/result.json) record the exact rates, training dates and denominators. The [sensitivity check](../../evals/strategies/peer_visibility/analogue/sensitivity.json) resamples hosts and weeks separately. The [historical design](../../evals/strategies/peer_visibility/analogue/DESIGN.md) records the inclusion rule and score chosen before opening this experiment’s outcomes.

## New-site prototype

For a registered site and query, RankSim grades the site's best organic position in a qualifying clean reading nearest launch day 90 within days 87–93. It stores the target URL’s position separately. A complete depth-50 absence is an observed outcome. An unavailable or shallow reading leaves the outcome unknown. The owner’s day-60 goal is a 90% hit rate under position tolerances, with page-one precision and recall guardrails. [Product outcome](../plan/IMPLEMENTATION_SPEC.md) · [Forecast targets](../plan/BUILD_PLAN_ROAD_TO_90.md)

At upload, evidence can come from consecutive earlier launches with prelaunch target lists and complete tracking histories. Retaining the difficult queries and sites that never entered the top 50 identifies the denominator. Relevant comparisons include a constant entry prior and an estimate pooled across similar niches, query difficulties and launch types. The free-panel model's fallback is 0.16. RankSim already implements the cohort join for paired launch-era inputs and day-90 outcomes. [Cohort implementation](../../src/aeo/ranksim/forecast/paidset.py) · [Forecast evidence](../plan/STATUS.md)

**Worked example.** Here a family groups near-identical searches and shared landing pages, using the target list known before launch. Suppose a new contractor site is still absent for “excavation estimating software” on days 14 and 30. Among six separately registered, fully observed topic families outside estimating, four had at least one query in the top 50 on both dates. A comparable site had zero of six. The proposed predictor can assign different entry probabilities on estimating. The 4/6 and 0/6 are illustrative inputs. Real earlier launches must determine the probabilities.

The [research prototype](../../evals/strategies/peer_visibility/prototype/peer_entry.py) uses the fraction of other fully measured families visible on both day 14 and day 30. Each family counts once. A query qualifies when every registered query in its own family was observed outside the top 50 on both dates. The script compares day-90 entry probabilities from the saved baseline, the recalibrated baseline and the baseline with the peer feature. Each contributing site gets equal total weight. Training uses other sites with outcomes available before the test forecast. It reports exclusions and uses the exact stage dates, including day 90, for this narrower experiment.

Absence on the two sampled dates leaves intervening days unknown. An additional check could restrict the analysis to families absent on every available reading by cutoff, and exclude searches sharing the same landing page. Valid estimates depend on preassigned families, coverage, a consistent reader context and enough independent sites. The prototype compares probability forecasts using squared error (Brier loss). Genuine commercial launch outcomes are still needed. The historical analogue measures a different population, horizon and outcome.

**What is new relative to RankSim.** The project has already scored variations of copying a neighboring query’s rank and already calculates site strength, result-list turnover and Search Console signals. The experiment asks whether a launch’s sustained visibility across independently chosen topics forecasts *later entry on a target that is still absent*. It changes the entry probability and leaves the conditional position model intact for the first comparison. [Earlier transfer experiments](../../evals/claude/r2/t1-mechanisms/notes.md#L27-L46) · [Current updater features](../../src/aeo/ranksim/forecast/updater.py#L120-L128)

Sharing information across related time series has precedents in statistical forecasting. [Berry and West](https://arxiv.org/abs/1805.05232)

## Measurements that distinguish competing explanations

**Repeatability.** Same-query, same-setting repeats estimate short-term variation. Paired observations with just the city or device changed quantify sensitivity to that setting. Independent time blocks help identify session clustering and cache reuse. Separate distributions for pair reversals, top-ten membership, site rank and interval coverage distinguish different notions of stability.

**Indexing.** For an authorized site, dated URL Inspection responses report the indexed version, canonical and last Google crawl. The first observation of indexing brackets an event in time. Search Console positions are impression-weighted and some query rows are omitted. An absent Search Console row alone cannot establish a complete top-50 absence. [URL Inspection](https://developers.google.com/webmaster-tools/v1/urlInspection.index/inspect) · [Search Console position](https://support.google.com/webmasters/answer/7042828?hl=en) · [Search Analytics data limits](https://developers.google.com/webmaster-tools/v1/how-tos/all-your-data)

**Confounding.** Difficulty, the number of targets, launch date, niche, links and sitewide releases can influence an entire portfolio. A matched placebo would use peer readings from a different site with similar timing, niche and query difficulty. A gain that survived that substitution would weaken the interpretation that the site’s own traction supplied the signal. A comparison restricted to previously unseen sites and later launches would test transfer.

## Interpretation of validation evidence

The prototype’s matched comparison uses identical eligible rows and site-weighted Brier loss. A later independent reading would be stronger if the peer model beat the recalibrated baseline, showed calibration across probability groups and preserved coverage on difficult searches. Full-product evidence would additionally require conditional rank error, interval width and coverage, the original hit rule, page-one precision and recall, and named-rival above/below accuracy against the last observed order. A correct entry call can coexist with an incorrect list order.

**How much evidence is enough.** A synthetic planning exercise assumed 20 queries per independent site, a five-percentage-point improvement in the product hit rate, 30% paired disagreement and within-site correlation of 0.15. In 4,000 simulations, ten sites gave about 9% power. At 180 sites it was about 79.5%. With correlation 0.05 the estimate was about 92 sites, and with 0.30 it was about 313. These are sensitivity calculations for the hit-rate comparison. A sample estimate for Brier loss depends on a different distribution of paired errors. These assumed counts illustrate why ten sites can detect measurement failures while offering little power for a small hit-rate gain.

## Edit effects as a separate research question

A delayed-rollout design pairs comparable page/topic groups on consenting sites and randomly assigns immediate or later release of one defined edit. Grouping pages that compete for the same query reduces interference. Analysis by original assignment at a fixed date retains slow-to-recrawl pages. Deployment logs, crawl times, sitewide releases and contemporaneous competitors help interpret average effects. An observational model that predicts tomorrow’s order still needs intervention evidence before attributing a change to an edit. [Randomized experiments with interference](https://pmc.ncbi.nlm.nih.gov/articles/PMC2600548/) · [Recrawl timing](https://developers.google.com/search/docs/crawling-indexing/ask-google-to-recrawl)

## Reproduction

The [research files](../../evals/strategies/peer_visibility/README.md) include the experiment designs, scripts, checked data source, numerical results, synthetic power study and seven prototype checks. The [forecast system status](../plan/STATUS.md) records the historical proxy results on the existing model.
