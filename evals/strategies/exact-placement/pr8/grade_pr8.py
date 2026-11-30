"""Read the frozen historical RankSim statements and join exact URL paths to observed results."""

import argparse
from collections import Counter, defaultdict
import csv
import io
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

COMMIT = "29a7cf84a7240d3f6472408c77482f628c7f7ce8"
NEW = {"/all-in-one-heavy-civil-software", "/all-in-one-dirt-work-software"}
SOURCES = {
    "d7": "evals/forward-2026-11-09/baseline_serp.csv",
    "d14": "evals/forward-2026-11-13/outcome_serp.csv",
}


def read(repo, path):
    return subprocess.check_output(
        ["git", "-C", str(repo), "show", f"{COMMIT}:{path}"]
    ).decode("utf-8-sig")


def own_path(url):
    s = urlsplit(url)
    if (s.hostname or "").lower().removeprefix("www.") != "smartcrewhq.com":
        return None
    return s.path.rstrip("/") or "/"


def parse_forecasts(repo):
    report = read(repo, "smartcrew/pr8-v3-compare.txt")
    table = report.split("query\tlive\tv2\tv3\n", 1)[1].split("\n\n", 1)[0]
    v3 = []
    for l in table.splitlines():
        q, _, _, last = l.split("\t")
        m = re.fullmatch(r"(\d+) of (\d+) (/\S*)", last)
        if not m:
            raise ValueError(l)
        v3.append(
            dict(
                version="v3_selected",
                query=q,
                path=m[3],
                candidate_slot=int(m[1]),
                set_size=int(m[2]),
            )
        )
    first = read(repo, "smartcrew/pr8-predicted.txt")
    sections = re.split(r"(?m)^Query: ([^\n]+)\n", first)[1:]
    v1 = []
    for query, paragraph in zip(sections[::2], sections[1::2]):
        for url, slot, k in re.findall(
            r"(?m)^  (https?://[^ ]+) \|[^\n]+?\| after (\d+) of (\d+) \|", paragraph
        ):
            if own_path(url) in NEW:
                v1.append(
                    dict(
                        version="v1_all_new_pages",
                        query=query,
                        path=own_path(url),
                        candidate_slot=int(slot),
                        set_size=int(k),
                    )
                )
    assert (
        len(v3) == 16
        and len(v1) == 32
        and set((x["query"], x["path"]) for x in v1)
        == {(x["query"], url) for x in v3 for url in NEW}
    )
    return v3 + v1


def join(repo, output):
    forecasts = parse_forecasts(repo)
    for day, path in SOURCES.items():
        serps = defaultdict(list)
        for row in csv.DictReader(io.StringIO(read(repo, path))):
            serps[row["query"]].append(
                (int(row["position"]), row.get("url") or row["link"])
            )
        for forecast in forecasts:
            organic = sorted(serps.get(forecast["query"], []))
            found = [i for i, url in organic if own_path(url) == forecast["path"]]
            forecast[day + "_count"] = len(organic)
            forecast[day + "_max_slot"] = max((i for i, _ in organic), default=None)
            forecast[day + "_position"] = min(found) if found else None
            forecast[day + "_status"] = (
                "observed"
                if found
                else "absent_from_capture"
                if organic
                else "query_not_measured"
            )
            forecast[day + "_best_site"] = min(
                (i for i, url in organic if own_path(url)), default=None
            )
    with (output / "rows.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(forecasts[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(forecasts)
    summary = {}
    for name, rows in {
        "v3_all_selected": forecasts[:16],
        "v3_new_selected": [x for x in forecasts[:16] if x["path"] in NEW],
        "v1_new_full": forecasts[16:],
    }.items():
        summary[name] = {}
        for day in SOURCES:
            found = [x for x in rows if x[day + "_position"] is not None]
            proj = [x for x in rows if x["candidate_slot"] <= 10]
            summary[name][day] = {
                "rows": len(rows),
                "counts_returned": dict(Counter(x[day + "_count"] for x in rows)),
                "depth_returned": dict(Counter(x[day + "_max_slot"] for x in rows)),
                "not_measured": sum(
                    x[day + "_status"] == "query_not_measured" for x in rows
                ),
                "observed_exact_urls": len(found),
                "same_number_when_observed": sum(
                    x[day + "_position"] == x["candidate_slot"] for x in found
                ),
                "site_present": sum(x[day + "_best_site"] != None for x in rows),
                "candidate_slot_up_to_10": len(proj),
                "of_those_exact_url_observed": sum(
                    x[day + "_position"] != None for x in proj
                ),
                "observed_rows": [
                    [
                        x["query"],
                        x["path"],
                        x["candidate_slot"],
                        x["set_size"],
                        x[day + "_position"],
                    ]
                    for x in found
                ],
            }
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repo", type=Path)
    p.add_argument("out", type=Path)
    opt = p.parse_args()
    opt.out.mkdir(exist_ok=True, parents=True)
    join(opt.repo, opt.out)
