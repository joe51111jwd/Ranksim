"""A prespecified exact-rank test. Offline after downloading the three pinned files."""

import argparse
import ast
import csv
import gzip
import hashlib
import io
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile

import numpy as np
from scipy.stats import norm

HASHES = {
    "queries.csv": (
        "sha256",
        "653ef0387f8467abed0db9bf3acdbfde5dc6c83ff0448a993608d8cc05c0029d",
    ),
    "links.zip": (
        "sha256",
        "8f3f045c4c5d54cbf6864e3df068a1b84b010260721e16b7685a71897839d201",
    ),
    "orcas.tsv.gz": ("md5", "4b9350bf997c5c0eaa562be81c796981"),
}
RIVALS = {
    "wikipedia.org",
    "facebook.com",
    "linkedin.com",
    "instagram.com",
    "youtube.com",
}
MULTI = {
    "co.uk",
    "org.uk",
    "ac.uk",
    "gov.uk",
    "com.au",
    "co.nz",
    "co.za",
    "co.in",
    "com.br",
    "com.mx",
    "co.jp",
    "co.kr",
    "com.cn",
}
DOMAIN = re.compile(
    r"^(?:https?://)?(?:www\.)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?:[/?#][^\s]*)?$",
    re.I,
)


def host(u):
    u = u.lower().strip()
    if not u:
        return ""
    try:
        return (
            (urlsplit(u if "://" in u else "//" + u).hostname or "")
            .strip(".")
            .removeprefix("www.")
        )
    except ValueError:
        return ""


def site(u):
    h = host(u).split(".")
    size = 3 if ".".join(h[-2:]) in MULTI else 2
    return ".".join(h[-size:]) if len(h) >= 2 else ""


def path_key(u):
    v = urlsplit(u if "://" in u else "//" + u)
    return (host(u), v.path.rstrip("/"), v.query, v.fragment)


def normalize(s):
    return " ".join(s.casefold().split())


def identity(s):
    return "".join(re.findall(r"[a-z0-9]+", s.lower()))


def even(s):
    toks = " ".join(sorted(set(re.findall("[a-z0-9]+", s.lower()))))
    return int(hashlib.sha256(toks.encode()).hexdigest()[:8], 16) % 2 == 0


def wilson(x, n):
    if not n:
        return None
    z = norm.ppf(0.975)
    p = x / n
    u = 1 + z * z / n
    a = (p + z * z / (2 * n)) / u
    b = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / u
    return [float(a - b), float(a + b)]


def estimate(x, n):
    return {
        "hits": int(x),
        "n": int(n),
        "rate": x / n if n else None,
        "wilson_95": wilson(x, n),
    }


def clusters(rows, key, counts):
    by = defaultdict(lambda: [0, 0])
    rng = np.random.default_rng(20261130)
    for r in rows:
        x, n = counts(r)
        by[r[key]][0] += x
        by[r[key]][1] += n
    if not by:
        return None
    a = np.array(list(by.values()))
    res = []
    for _ in range(4000):
        x, n = a[rng.integers(len(a), size=len(a))].sum(axis=0)
        if n:
            res.append(x / n)
    return np.quantile(res, [0.025, 0.975]).tolist() if res else None


def summarize(rows):
    rows = [r for r in rows if r["organic"]]
    hit = sum(r["rank"] == 1 for r in rows)
    return {
        **estimate(hit, len(rows)),
        "distinct_targets": len({r["target"] for r in rows}),
        "present_somewhere": sum(r["rank"] is not None for r in rows),
        "absence_or_below_capture": sum(r["rank"] is None for r in rows),
        "slot_two_hits": sum(r["rank"] == 2 for r in rows),
        "expected_uniform_random_hits": sum(
            1 / len(r["organic"]) for r in rows if r["rank"] is not None
        ),
        "site_bootstrap_95": clusters(rows, "target", lambda r: (r["rank"] == 1, 1)),
        "rank_histogram": dict(Counter(str(r["rank"]) for r in rows)),
    }


def build(data):
    for name, (kind, expected) in HASHES.items():
        with (data / name).open("rb") as f:
            if hashlib.file_digest(f, kind).hexdigest() != expected:
                raise ValueError("Mismatched " + name)
    meta = [
        r
        for r in csv.DictReader((data / "queries.csv").open())
        if r["dataset"] == "ORCAS"
    ]
    reserved = [r for r in meta if even(r["query"])]
    nav = [r for r in reserved if r["label"] == "Navigational"]
    hist = {normalize(r["query"]): defaultdict(set) for r in nav}
    with gzip.open(data / "orcas.tsv.gz", "rb") as f:
        wanted = {s.encode(): s for s in hist}
        for ln in f:
            cols = ln.rstrip(b"\r\n").split(b"\t")
            if len(cols) == 4:
                key = b" ".join(cols[1].lower().split())
                if key in wanted:
                    u = cols[3].decode("utf-8", "replace")
                    s = site(u)
                    if s:
                        hist[wanted[key]][s].add(u)
    predictions = []
    for r in nav:
        q = r["query"]
        h = hist[normalize(q)]
        literal = q.strip() if DOMAIN.fullmatch(q.strip()) else ""
        literal_site = site(literal) if literal else ""
        stem = identity(q)
        matches = [s for s in h if identity(s.split(".")[0]) == stem and len(stem) >= 4]
        target = (
            literal_site
            if literal_site and literal_site in h
            else matches[0]
            if not literal and len(matches) == 1
            else ""
        )
        top = [s for s in h if len(h[s]) == max(map(len, h.values()))]
        predictions.append(
            {
                "id": r["ID"],
                "query": q,
                "target": target,
                "literal": literal,
                "saw_click": bool(h),
                "plurality": top[0] if len(top) == 1 else "",
                "click_sites": len(h),
            }
        )
    return meta, reserved, nav, predictions


def grade(preds, data):
    requested_ids = {pred["id"] for pred in preds}
    with ZipFile(data / "links.zip") as z:
        rows = {
            r["ID"]: r
            for r in csv.DictReader(
                io.TextIOWrapper(z.open("benchmark_dataset_links.csv"))
            )
            if r["ID"] in requested_ids
        }
    for pred in preds:
        row = rows.get(pred["id"])
        organic = ast.literal_eval(row["links_serp"]) if row else []
        if not all(isinstance(u, str) and site(u) for u in organic):
            raise ValueError("Unexpected SERP URL")
        pred["organic"] = organic
        sites = [site(url) for url in organic]
        for field, name in [
            ("target", "rank"),
            ("literal", "literal_rank"),
            ("plurality", "plurality_rank"),
        ]:
            s = site(pred[field]) if pred[field] else ""
            pred[name] = sites.index(s) + 1 if s and s in sites else None
        pred["rivals"] = {}
        for pos, url in enumerate(organic, 1):
            s = site(url)
            if s != pred["target"] and s not in pred["rivals"]:
                pred["rivals"][s] = pos


def main(data, audit=None):
    meta, reserved, nav, preds = build(data)
    grade(preds, data)
    primary = [r for r in preds if r["target"]]
    literal = [r for r in preds if r["literal"] and r["organic"]]
    broad = [r for r in preds if r["plurality"] and r["organic"]]
    eligible = [r for r in primary if r["organic"]]
    fixed = Counter()
    wins = Counter()
    if audit is not None:
        with audit.open("w", newline="", encoding="utf-8") as stream:
            table = csv.writer(stream, lineterminator="\n")
            table.writerow(
                [
                    "query_id",
                    "query",
                    "primary_target",
                    "explicit_domain",
                    "google_recorded_depth",
                    "first_recorded_organic_url",
                    "observed_target_slot",
                    "distinct_rivals",
                    "rivals_above_target_or_target_absent",
                ]
            )
            for record in sorted(primary, key=lambda v: int(v["id"])):
                above = [
                    site
                    for site, pos in record["rivals"].items()
                    if record["rank"] is None or pos < record["rank"]
                ]
                table.writerow(
                    [
                        record["id"],
                        record["query"],
                        record["target"],
                        bool(record["literal"]),
                        len(record["organic"]),
                        record["organic"][0] if record["organic"] else "",
                        record["rank"],
                        len(record["rivals"]),
                        "|".join(above),
                    ]
                )

    def count(r, domains=None):
        positions = [
            p for s, p in r["rivals"].items() if domains is None or s in domains
        ]
        return sum(r["rank"] is not None and r["rank"] < p for p in positions), len(
            positions
        )

    for r in eligible:
        for s, p in r["rivals"].items():
            if s in RIVALS:
                fixed[s] += 1
                wins[s] += int(r["rank"] is not None and r["rank"] < p)

    def rivals(ds):
        x = sum(count(r, ds)[0] for r in eligible)
        n = sum(count(r, ds)[1] for r in eligible)
        return {
            "wins": x,
            "pairs": n,
            "rate": x / n if n else None,
            "site_bootstrap_95": clusters(eligible, "target", lambda r: count(r, ds)),
        }

    path_literals = [r for r in literal if path_key(r["literal"])[1]]
    exemplars = sorted(
        eligible, key=lambda r: hashlib.sha256(r["query"].encode()).hexdigest()
    )[:10]
    return {
        "predeclared_design_sha256": hashlib.sha256(
            Path(__file__).with_name("NAV_DESIGN.md").read_bytes()
        ).hexdigest(),
        "input_hashes": HASHES,
        "orcas_total": len(meta),
        "reserved_queries": len(reserved),
        "reserved_nav_queries": len(nav),
        "reserved_nav_with_clicks": sum(r["saw_click"] for r in preds),
        "primary_before_label": len(primary),
        "missing_primary_lists": len(primary) - len(eligible),
        "primary": summarize(primary),
        "primary_literal": summarize([r for r in primary if r["literal"]]),
        "primary_nonliteral": summarize([r for r in primary if not r["literal"]]),
        "primary_complete_ten": summarize(
            [r for r in primary if len(r["organic"]) == 10]
        ),
        "literal_without_history_requirement": summarize(
            [
                {**r, "rank": r["literal_rank"], "target": site(r["literal"])}
                for r in literal
            ]
        ),
        "literal_host_top1": estimate(
            sum(host(r["organic"][0]) == host(r["literal"]) for r in literal),
            len(literal),
        ),
        "explicit_path_top1": estimate(
            sum(
                path_key(r["organic"][0]) == path_key(r["literal"])
                for r in path_literals
            ),
            len(path_literals),
        ),
        "plurality_called_all_nav": summarize(
            [
                {**r, "rank": r["plurality_rank"], "target": r["plurality"]}
                for r in broad
            ]
        ),
        "plurality_complement": summarize(
            [
                {**r, "rank": r["plurality_rank"], "target": r["plurality"]}
                for r in broad
                if not r["target"]
            ]
        ),
        "plurality_primary": summarize(
            [
                {**r, "rank": r["plurality_rank"], "target": r["plurality"]}
                for r in broad
                if r["target"]
            ]
        ),
        "plurality_primary_same_nomination": sum(
            r["plurality"] == r["target"] for r in primary
        ),
        "all_rivals": rivals(None),
        "fixed_rivals": rivals(RIVALS),
        "per_fixed_rival": {
            s: {"wins": wins[s], "n": fixed[s]} for s in sorted(RIVALS)
        },
        "all_wins_conditional_on_having_rivals": estimate(
            sum(count(r)[0] == count(r)[1] for r in eligible if count(r)[1]),
            sum(bool(count(r)[1]) for r in eligible),
        ),
        "examples": [
            {
                "query": r["query"],
                "target": r["target"],
                "observed_target_rank": r["rank"],
                "observed_organic_links": r["organic"],
            }
            for r in exemplars
        ],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("directory", type=Path)
    p.add_argument(
        "--audit",
        type=Path,
        help="Write the 50 primary nominations and observed outcomes as CSV",
    )
    args = p.parse_args()
    print(json.dumps(main(args.directory, args.audit), indent=2, allow_nan=False))
