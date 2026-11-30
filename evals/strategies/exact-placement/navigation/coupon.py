import collections, csv, hashlib, json, re
from pathlib import Path
from official import DOMAIN, site, identity, estimate, clusters

SUFFIX = re.compile(
    r"\s+(?:coupons?|(?:promo(?:tional)?|discount|coupon)\s+codes?)\s*$", re.I
)


def measure(d):
    queries = {
        row["keywords"].strip().lower()
        for row in csv.DictReader((d / "goker1queries.csv").open())
    }
    data = (d / "coupon_serps.csv").read_bytes()
    assert (
        hashlib.sha256(data).hexdigest()
        == "73fe29fb7e2509a2711ff51c12133f8d66dff9af73373438f3d10b7e47aee9a4"
    )
    fields = collections.defaultdict(
        lambda: collections.defaultdict(lambda: collections.defaultdict(set))
    )
    for row in csv.DictReader(data.decode("utf-8-sig").splitlines()):
        s = site(row["link"])
        pos = int(row["serp_position"])
        q = row["query"].strip().lower()
        if s and pos <= 10:
            fields[q][row["engine"]][pos].add(s)
    cases = []
    nominated = 0
    missing_google = 0
    all_complete = 0
    for q in sorted(queries):
        b = SUFFIX.sub("", q)
        if b == q:
            continue
        bing, google = fields[q]["bing"], fields[q]["google"]
        all_complete += int(all(k in google for k in range(1, 11)))
        domains = set().union(*bing.values()) if bing else set()
        if DOMAIN.fullmatch(b):
            target = site(b)
        else:
            stem = identity(b)
            matches = [
                s
                for s in domains
                if len(stem) >= 4 and identity(s.split(".")[0]) == stem
            ]
            if len(matches) != 1:
                continue
            target = matches[0]
        nominated += 1
        if 1 not in google:
            missing_google += 1
            continue
        seen = [pos for pos, ss in google.items() if target in ss]
        first = min(seen, default=None)
        rival = {}
        for pos, ss in google.items():
            for s in ss - {target}:
                rival[s] = min(pos, rival.get(s, pos))
        cases.append(
            {
                "query": q,
                "target": target,
                "hit": google[1] == {target},
                "hit2": (first == 2 and google[2] == {target}),
                "seen": bool(seen),
                "complete": all(k in google for k in range(1, 11)),
                "n": len(rival),
                "wins": sum(first is not None and p > first for p in rival.values()),
                "slot_one_tied": len(google[1]) > 1,
            }
        )

    def stats(c):
        return {
            **estimate(sum(x["hit"] for x in c), len(c)),
            "site_ci": clusters(c, "target", lambda r: (r["hit"], 1)),
            "slot2_hits": sum(x["hit2"] for x in c),
            "target_absent": sum(not x["seen"] for x in c),
            "slot_one_ties": sum(x["slot_one_tied"] for x in c),
            "rival_wins": sum(x["wins"] for x in c),
            "rival_pairs": sum(x["n"] for x in c),
        }

    return {
        "design_sha256": hashlib.sha256(
            Path(__file__).with_name("COUPON_DESIGN.md").read_bytes()
        ).hexdigest(),
        "source": "goker/comp-serp-data@6816c8512b00ed650a1a59c9eafb2e75384740b5",
        "unique_seeds": len(queries),
        "nominated": nominated,
        "missing_google": missing_google,
        "all_complete": all_complete,
        "results": stats(cases),
        "complete_ten": stats([x for x in cases if x["complete"]]),
        "examples": sorted(
            cases, key=lambda r: hashlib.sha256(r["query"].encode()).hexdigest()
        )[:5],
    }


if __name__ == "__main__":
    import sys

    print(json.dumps(measure(Path(sys.argv[1])), indent=2))
