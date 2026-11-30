"""Audit the original pre-publication PR41 predictions against a dated early observation."""

import argparse
from collections import Counter
import csv
from datetime import datetime
import gzip
import json
from pathlib import Path

from aeo.ranksim.draft_ledger import prediction_sha256
from aeo.ranksim.project import loose_key

ROOT = Path(__file__).resolve().parents[4]
LEDGER = ROOT / "evals/draft-ledger/smartcrew-pr41.jsonl"
RELEASE = "c9b0eaed31588d8cba6aedb5ff5d3d71392a8759"
SUBMISSION = "cbb50dab37cd1d7e6ae0d6c61ef3c1111436263a"
DAY = "2026-11-19"
PREVIOUS_PAIRS = (
    ROOT
    / "evals/claude/r2/samesite-check-design/samesite-2026-11-16_2026-11-17-pairs-by-day.csv"
)
OUT = "OUT10"


def frozen_pages():
    rows = [json.loads(line) for line in LEDGER.read_text().splitlines()]
    new = [r for r in rows if r["kind"] == "new"]
    release = {(r["url"], r["query"]): r for r in new if r["source_head"] == RELEASE}
    seen = set()
    for r in new:
        if r["source_head"] != SUBMISSION:
            continue
        key = r["url"], r["query"]
        released = release[key]
        if key in seen or r["text_sha256"] != released["text_sha256"]:
            raise ValueError(
                "Ambiguous submission or released text differs from the frozen draft"
            )
        seen.add(key)
        if datetime.fromisoformat(r["timestamp"]) >= datetime.fromisoformat(
            released["publish_date"]
        ):
            raise ValueError("Submission was already public at forecast time")
        check = prediction_sha256(
            source_head=r["source_head"],
            model_sha256=r["model_sha256"],
            url=r["url"],
            query=r["query"],
            position=r["predicted_position"],
            low=r["range_low"],
            high=r["range_high"],
            text_sha256=r["text_sha256"],
        )
        if check != r["prediction_sha256"]:
            raise ValueError("Frozen row digest does not match")
        yield r


def read_pulls(day):
    folder = ROOT / "evals/claude/serp" / day
    pulls = {}
    for path in sorted(folder.glob("pull-*")):
        queries = {}
        for chunk in sorted(path.glob("chunk-*.json.gz")):
            with gzip.open(chunk, "rt") as stream:
                archive = json.load(stream)
            for item in archive["items"]:
                if item["status"] != 200:
                    continue
                raw = json.loads(item["raw"])
                params = raw["searchParameters"]
                if (
                    params.get("gl"),
                    params.get("hl"),
                    params.get("engine"),
                    params.get("num"),
                ) != ("us", "en", "google", 10):
                    continue
                query = item["query"]
                if query != params["q"] or query in queries:
                    raise ValueError(f"Ambiguous capture in {chunk}: {query}")
                entries = {
                    r["position"]: r["link"]
                    for r in raw.get("organic", [])
                    if r.get("link") and r.get("position") in range(1, 11)
                }
                if len(entries) != len(
                    [
                        r
                        for r in raw.get("organic", [])
                        if r.get("position") in range(1, 11)
                    ]
                ):
                    raise ValueError(f"Duplicate or missing organic row for {query}")
                queries[query] = (item["start"], entries)
        pulls[path.name] = queries
    return pulls


def previous_rivals():
    # This published extract covers a subset of the previous board. Missing
    # URLs in it give no evidence that a rival was absent on November 16.
    rivals = {}
    with PREVIOUS_PAIRS.open(newline="") as stream:
        for row in csv.DictReader(stream):
            if row["day"] != "2026-11-16":
                continue
            query = rivals.setdefault(row["query"], {})
            for side in ("hi", "lo"):
                rank = float(row["pos_" + side])
                if rank.is_integer() and 1 <= rank <= 10:
                    url = row[side]
                    query.setdefault(loose_key("https://" + url), set()).add(int(rank))
    return rivals


def compare(row, capture, previous):
    if not capture:
        return None
    stamp, rivals = capture
    url = loose_key(row["url"])
    position = min(
        (slot for slot, rival in rivals.items() if loose_key(rival) == url),
        default=None,
    )
    complete = set(rivals) == set(range(1, 11))
    after = {loose_key(address): rank for rank, address in rivals.items()}
    incumbent_moves = [
        {
            "rival_url_key": key,
            "prior_rank": next(iter(ranks)),
            "later_rank": after.get(key, OUT if complete else None),
        }
        for key, ranks in sorted(previous.items())
        if len(ranks) == 1
    ]
    nearest = {}
    if position:
        for label, slot in [("above", position - 1), ("below", position + 1)]:
            if slot in rivals:
                nearest[label] = {"position": slot, "url": rivals[slot]}
    return {
        "captured_at": stamp,
        "adjacent_if_present": nearest,
        "observed_incumbent_changes": incumbent_moves,
        "depth_complete": complete,
        "observed": position if position else OUT if complete else None,
        "occupant_of_forecast_slot": rivals.get(row["predicted_position"]),
        "client_urls_seen": [
            {"position": slot, "url": rival}
            for slot, rival in sorted(rivals.items())
            if loose_key(rival).partition("/")[0] == url.partition("/")[0]
        ],
    }


def score():
    pulls = read_pulls(DAY)
    previous = previous_rivals()
    rows = []
    totals = {}
    for row in frozen_pages():
        rows.append(
            {
                "url": row["url"],
                "query": row["query"],
                "frozen_at": row["timestamp"],
                "prediction": row["predicted_position"],
                "low": row["range_low"],
                "high": row["range_high"],
                "observations": {
                    name: compare(
                        row, capture.get(row["query"]), previous.get(row["query"], {})
                    )
                    for name, capture in pulls.items()
                },
            }
        )
    for name in pulls:
        counts = Counter()
        for row in rows:
            obs = row["observations"][name]
            slot = obs["observed"] if obs else None
            if slot is None:
                counts["unknown"] += 1
                continue
            counts["measured"] += 1
            guess = row["prediction"] if row["prediction"] <= 10 else OUT
            counts["exact"] += int(guess == slot)
            counts["always_out_exact"] += int(slot == OUT)
            counts["actual_entries"] += int(slot != OUT)
            counts["entry_tp" if slot != OUT else "entry_fp"] += int(guess != OUT)
            counts["entry_fn" if slot != OUT else "entry_tn"] += int(guess == OUT)
            counts["frozen_range_hits"] += int(
                slot != OUT and row["low"] <= slot <= row["high"]
            )
        totals[name] = dict(counts)
    # Descriptive hindsight check only. A single fixed state for a URL/query
    # can match at most the frequency of its mode in these observed readings.
    mode_hits = measured_readings = repeated_cases = 0
    for row in rows:
        values = [
            obs["observed"]
            for obs in row["observations"].values()
            if obs is not None and obs["observed"] is not None
        ]
        if len(values) == len(pulls) and len(values) >= 2:
            mode_hits += max(Counter(values).values())
            measured_readings += len(values)
            repeated_cases += 1
    return {
        "day": DAY,
        "release_domain_count": 1,
        "urls": len({r["url"] for r in rows}),
        "planned_query_urls": len(rows),
        "pulls": totals,
        "posthoc_best_single_answer_across_these_readings": {
            "url_query_cases": repeated_cases,
            "observations": measured_readings,
            "maximum_matches": mode_hits,
        },
        "rows": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = json.dumps(score(), indent=2) + "\n"
    if args.out:
        args.out.write_text(result)
    else:
        print(result, end="")
