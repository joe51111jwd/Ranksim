"""Google exact-position reproducibility on a published 2020 multi-agent audit.

Install py7zr and pass path to the public Dataverse archive (1 MB). No live queries.
python -m pip install py7zr
curl -fL https://dataverse.harvard.edu/api/access/datafile/3824650 -o covid.7z
python analyze.py covid.7z > results.json
"""

import csv
import hashlib
import json
import math
import re
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
import py7zr

HASH = "450cf0e60b1e13a071c81ff052763f484d19a61917f1d76412dec446afe2e648"
OUT = 11


def agent_order(client, partition):
    return hashlib.sha256((partition + ":" + client).encode()).hexdigest()


def evaluate(folder, unique=True, partition="rank-audit-v1"):
    counts = defaultdict(Counter)
    selection = Counter()
    raw_repeats = 0
    n_groups = 0
    for file in sorted(folder.glob("*_google.csv")):
        q = file.name.removesuffix("_google.csv")
        per_agent = defaultdict(list)
        with file.open() as stream:
            for row in csv.DictReader(stream):
                per_agent[row["client"]].append(row["links"])
        for browser in ("chrome", "fire"):
            agents = sorted(
                (a for a in per_agent if a.startswith(browser)),
                key=lambda a: agent_order(a, partition),
            )
            row_lists = [per_agent[a] for a in agents]
            raw_repeats += sum(len(set(row[:10])) < 10 for row in row_lists)
            rankings = [
                (list(dict.fromkeys(row)) if unique else row)[:10] for row in row_lists
            ]
            assert all(len(r) == 10 for r in rankings)
            anchor = rankings[0]
            rest = rankings[1:]
            train = rest[: len(rest) // 2]
            test = rest[len(train) :]
            # For raw-source-order sensitivity, measure URL identity at slot.
            # For URL-rank forecasts, need one target/slot: first occurrence only.
            for i, url in enumerate(anchor):
                name = "anchor1" if i == 0 else "anchor2-3" if i < 3 else "anchor4-10"
                if url in anchor[:i]:
                    continue

                def position(r):
                    return r.index(url) + 1 if url in r else OUT

                observations = [position(r) for r in rest]
                train_y = [position(r) for r in train]
                test_y = [position(r) for r in test]
                fit = Counter(train_y)
                # Earliest observed slot wins ties; outside ordered last.
                mode = min(fit, key=lambda y: (-fit[y], y))
                freq = Counter(observations)
                n = len(observations)
                # A fixed uniform draw of target rows; every query/browser cell has equal weight
                # in the deduplicated primary analysis. Do not pool raw pairs as independent.
                c = sum(v * (v - 1) for v in freq.values()) / (n * (n - 1))
                counters = ("all", name, q + " " + browser)
                for k in counters:
                    cc = counts[k]
                    cc["cells"] += 1
                    cc["pair_agreement_mass"] += c
                    cc["plugin_mode_mass"] += max(freq.values()) / n
                    cc["outside_mass"] += freq[OUT] / n
                    cc["anchor_same_mass"] += freq[i + 1] / n
                    cc["modal_hits"] += test_y.count(mode)
                    cc["test"] += len(test_y)
                for threshold in (0, 0.75, 0.9, 1):
                    key = str(threshold)
                    selection["possible_" + key] += len(test_y)
                    if mode != OUT and fit[mode] / len(train_y) >= threshold:
                        selection["n_targets_" + key] += 1
                        selection["calls_" + key] += len(test_y)
                        selection["hits_" + key] += test_y.count(mode)
            n_groups += len(agents)

    def summarize(cc):
        n = cc["cells"]
        return {
            "targets": n,
            "pair_agreement_estimate": cc["pair_agreement_mass"] / n,
            "sqrt_mean_pair_agreement_estimate": math.sqrt(
                cc["pair_agreement_mass"] / n
            ),
            "empirical_modal_ceiling_on_this_archive": cc["plugin_mode_mass"] / n,
            "outside_rate": cc["outside_mass"] / n,
            "replicate_matches_anchor_rank": cc["anchor_same_mass"] / n,
            "train_mode_test_hits": cc["modal_hits"],
            "train_mode_test_opportunities": cc["test"],
            "train_mode_test_accuracy": cc["modal_hits"] / cc["test"],
        }

    return {
        "query_browser_agents": n_groups,
        "raw_top10s_with_repeated_url": raw_repeats,
        "metrics": {k: summarize(cc) for k, cc in counts.items()},
        "frozen_stability_gate": {
            str(t): {
                "targets_called": selection["n_targets_" + str(t)],
                "coverage": selection["calls_" + str(t)]
                / selection["possible_" + str(t)],
                "exact_hits": selection["hits_" + str(t)],
                "calls": selection["calls_" + str(t)],
                "total": selection["possible_" + str(t)],
            }
            for t in (0, 0.75, 0.9, 1)
        },
    }


if __name__ == "__main__":
    archive = Path(sys.argv[1])
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == HASH, "Wrong archive"
    with tempfile.TemporaryDirectory() as t:
        with py7zr.SevenZipFile(archive) as z:
            names = [
                n
                for n in z.getnames()
                if re.fullmatch(r"Misinfo_Submission/[^/]+_google\.csv", n)
            ]
            assert len(names) == 6
            z.extract(t, targets=names)
        folder = Path(t) / "Misinfo_Submission"
        variants = []
        for k in range(100):
            alt = evaluate(folder, partition=f"sensitivity-{k}")
            rule = alt["frozen_stability_gate"]["1"]
            variants.append(
                (
                    rule["exact_hits"] / rule["calls"],
                    rule["coverage"],
                    alt["metrics"]["all"]["train_mode_test_accuracy"],
                )
            )
        keys = ("unanimous_accuracy", "unanimous_coverage", "all_mode_accuracy")
        spread = {
            key: {
                "min": min(vals),
                "p10": sorted(vals)[9],
                "median": (sorted(vals)[49] + sorted(vals)[50]) / 2,
                "p90": sorted(vals)[89],
                "max": max(vals),
            }
            for key, vals in zip(keys, zip(*variants))
        }
        spread["splits_with_unanimous_accuracy_at_least_0.9"] = sum(
            x[0] >= 0.9 for x in variants
        )
        print(
            json.dumps(
                {
                    "sensitivity_100_repartitions": spread,
                    "source_doi": "10.7910/DVN/IJKIN3",
                    "primary_unique_order": evaluate(folder),
                    "raw_first_occurrence_sensitivity": evaluate(folder, False),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
