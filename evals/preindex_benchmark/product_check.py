"""Check the shipped board on preselected real lists, with the target removed."""

import argparse
import csv
import json
from collections import Counter
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmark import load_boards

from aeo.crawl.urls import normalize_url
from aeo.ranksim.preindex import run_preindex
from aeo.ranksim.preindex_flights import stable_hash
from aeo.ranksim.project import create_project, import_serp_csv
from aeo.ranksim.store import RsPage, open_session
from aeo.ranksim.workspace import load_meta, save_meta


def html_from_fields(row):
    # The public archive provides publisher fields rather than original HTML.
    return (
        f"<!doctype html><html><head><title>{escape(row.title)}</title>"
        f'<meta name="description" content="{escape(row.meta, quote=True)}"></head><body>'
        f"<main><h1>{escape(row.h1)}</h1><p>{escape(row.body)}</p></main></body></html>"
    )


def select_targets(frame):
    pool = frame[frame.test & frame.usable].copy()
    pool["choice"] = [stable_hash(f"{row.search_id}|{row.url}") for row in pool.itertuples()]
    pool = pool.sort_values(["choice", "url", "search_id"])
    selected = []
    seen = set()
    for row in pool.itertuples():
        if row.search_id in seen:
            continue
        rivals = frame[(frame.search_id == row.search_id) & (frame.family != row.family)]
        if rivals.empty:
            continue
        selected.append((row, rivals.sort_values("rank")))
        seen.add(row.search_id)
        if len(selected) == 12:
            break
    return selected


def check_one(case, target, rivals):
    project = create_project(
        "Board", target.site, [target.search], root=case, discover_sitemap=False, created="2020-03-11"
    )
    meta = load_meta(project)
    meta.competitors = sorted(set(rivals.site))
    save_meta(project, meta)
    database = f"sqlite:///{case}/pages.sqlite"
    path = case / "rivals.csv"
    with path.open("w", newline="") as out, open_session(database) as session:
        writer = csv.writer(out)
        writer.writerow(["query", "url", "position"])
        for index, other in enumerate(rivals.itertuples(), 1):
            # Collapse the gap left by the target and other same-family results.
            writer.writerow([target.search, other.url, index])
            if other.usable:
                session.merge(
                    RsPage(
                        url=other.url,
                        domain=other.site,
                        raw_html=html_from_fields(other),
                        status="fetched",
                        fetched_at=datetime.fromisoformat(other.scrape_date).replace(tzinfo=timezone.utc),
                    )
                )
        session.commit()
    import_serp_csv(project, path, snapshot_date=target.serp_date)
    result = run_preindex(project, [(target.url, html_from_fields(target))], database=database)
    board = result["queries"][0]
    assert board["observed_site_position"] is None and board["observed_url_position"] is None
    truth = {normalize_url(other.url): other.rank for other in rivals.itertuples()}
    assert len(board["observed"]) == len(rivals)
    actual_slot = 1 + sum(p < target.rank for p in truth.values())
    hits = 0.0
    scored = 0
    for other in board["observed"]:
        comparison = other["comparison"]
        if comparison in ("ahead", "behind", "tie"):
            ahead = truth[normalize_url(other["url"])] < target.rank
            scored += 1
            hits += 0.5 if comparison == "tie" else float((comparison == "ahead") == ahead)
    return dict(
        query=target.search,
        country=target.gl,
        target_url=target.url,
        status=board["status"],
        confidence=board["confidence"],
        model=result["model"],
        rivals=len(rivals),
        scored_rivals=scored,
        pairwise_hits=hits,
        actual_slot=actual_slot,
        predicted_slot=board["predicted_slot"],
        low=board["slot_low"],
        high=board["slot_high"],
    )


def evaluate(archive, root):
    frame, _ = load_boards(archive)
    cases = []
    for n, (target, rivals) in enumerate(select_targets(frame)):
        case = root / str(n)
        case.mkdir()
        cases.append(check_one(case, target, rivals))
    pairs = sum(c["rivals"] for c in cases)
    scored = sum(c["scored_rivals"] for c in cases)
    hits = sum(c["pairwise_hits"] for c in cases)
    points = [c for c in cases if c["predicted_slot"] is not None]
    bounds = [c for c in cases if c["low"] is not None]
    return dict(
        cases=cases,
        status_counts=dict(Counter(c["status"] for c in cases)),
        decisions=scored,
        eligible_rival_pairs=pairs,
        hits=hits,
        conditional_pairwise_accuracy=hits / scored if scored else None,
        pairwise_coverage=scored / pairs,
        point_slots=len(points),
        point_slot_mae=(
            sum(abs(c["predicted_slot"] - c["actual_slot"]) for c in points) / len(points) if points else None
        ),
        conditional_ranges=len(bounds),
        covered_actual_slots=sum(c["low"] <= c["actual_slot"] <= c["high"] for c in bounds),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive", type=Path)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    with TemporaryDirectory() as folder:
        out = json.dumps(evaluate(args.archive, Path(folder)), indent=2) + "\n"
    if args.out:
        args.out.write_text(out)
    else:
        print(out, end="")
