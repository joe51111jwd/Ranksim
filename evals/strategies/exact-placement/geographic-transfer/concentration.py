"""Descriptive positive-case clustering in the already-scored forward experiment."""

import gzip
import json
from collections import Counter

from forward import ROOT, read_day


def metrics(counts):
    n = sum(counts.values())
    return {
        "unique": len(counts),
        "largest_count": max(counts.values(), default=0),
        "largest_share": max(counts.values(), default=0) / n if n else None,
    }


truth = read_day(17)
queries = Counter()
urls = Counter()
q_url = Counter()
city = Counter()
positives = 0
all_queries = set()
all_places = set()
with gzip.open(ROOT / "predictions.jsonl.gz", "rt") as f:
    for line in f:
        key, old, out, nominees = json.loads(line)
        q, loc = key
        if (q, loc) not in truth:
            continue
        all_queries.add(q)
        all_places.add(loc)
        for url, peer, challenger in nominees:
            if url in truth[(q, loc)].top:
                positives += 1
                queries[q] += 1
                urls[url] += 1
                q_url[q, url] += 1
                city[loc] += 1
out = dict(
    graded_queries=len(all_queries),
    graded_places=len(all_places),
    nominee_positives=positives,
    by_query=metrics(queries),
    by_url=metrics(urls),
    by_query_url=metrics(q_url),
    by_location=metrics(city),
)
assert positives == json.loads((ROOT / "result.json").read_text())["test"]["appeared"]
(ROOT / "concentration.json").write_text(json.dumps(out, indent=2) + "\n")
print(out)
