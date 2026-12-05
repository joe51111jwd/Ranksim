# Pre-index replay example

Use [replay.py](replay.py) to compare a local site draft bundle (a folder containing HTML files and a `manifest.csv`) against archived Google SERP captures and generate a standalone offline HTML report.

## Run

With RankSim installed, run the replay from the repository root with your site domain, draft bundle directory, and output path:

```bash
python examples/preindex/replay.py /tmp/preindex-report.html \
  --site www.example.com \
  --bundle data/drafts \
  --saved-html data/saved_html \
  --captures evals/claude/serp/2026-11-19/pull-a
```

The replay uses the normal `project import-capture` and `project preindex` commands, a temporary database, and the bundled lexical scorer. It reads only local inputs and needs no provider credentials. Result capture times come from the original records. Stored-page timestamps reflect when the archived HTML was loaded locally.
