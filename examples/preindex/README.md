# SmartCrew pre-index example

Open [the complete offline report](smartcrew.html) to compare six SmartCrew draft pages with the organic results and search features Google showed for eight U.S. English searches on November 19, 2026. Each query includes the recorded URL order, the page the simulator selected and the evidence available for comparing it to each rival.

The searches are `dirt work software`, `heavy civil software`, `best software for small dirt work contractors`, `best excavation contractor software`, `earthwork estimating software`, `heavyjob alternative`, `construction job costing software` and `construction software pricing`. They span the product category, a competitor alternative and broader buying queries. [Original Google captures](../../evals/claude/serp/2026-11-19/pull-a)

The archive has 80 organic results, 80 titles and 69 snippets. Seven external result rows across five searches have archived full-page HTML. For `earthwork estimating software`, the Reddit result observed at #3 and Capterra at #5 both scored above the submitted dirt-work page on full-page content. The remaining eight comparisons are unknown. For `heavyjob alternative`, the HCSS draft scored above the ten rival result excerpts on title and description match. Zero competitor HTML copies were available for that query, so its page-level placement is unresolved.

The site-history check hid 26 rankings from 26 domains across the eight searches. Its mean error was 2.31 places versus 2.46 for the midpoint. The query-bootstrap interval for that improvement ran from −0.05 to +0.47 places, so the board withheld the new-domain reference slot.

The six HTML files come from an October 29 pull-request build for an established domain. Four of the eight captured searches already contained a SmartCrew result. The board shows those observations and excludes them from the external comparisons. This replay demonstrates the upload and comparison workflow. Its output supplies no prospective accuracy measurement for a brand-new site. [Draft manifest](../../smartcrew/pr8_v3/manifest.csv) · [Retained rival HTML](../../smartcrew/saved_html/manifest.csv)

## Reproduce

With RankSim installed, run the replay from the repository root and choose an output path.

```bash
python examples/preindex/replay.py /tmp/smartcrew-preindex.html
```

The replay uses the normal `project import-capture` and `project preindex` commands, a temporary database, and the bundled lexical scorer. It reads only repository inputs and needs no provider credentials. Result capture times come from the original records. Stored-page timestamps reflect when the archived HTML was loaded locally.
