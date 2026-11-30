#!/usr/bin/env python3
"""Day-30 peer search experiment. Standard library only. No empirical result is bundled.

Input is CSV, one row for EVERY target query frozen on or before a site's launch,
including targets that never rank. Use one canonical site ID per independent site,
one launch per site, one locale/device throughout, and preassigned query families.
Do not infer families, targets or the site roster from eventual rankings. Include
the abandoned/failing launches in the chosen cohort. No other site may be an alias
of the validation site. The program cannot verify those assumptions from the CSV.

Required columns (order unimportant):
  site,query,family,launched_at,registered_at,forecast_at,baseline_p,baseline_at
  rank_d14,taken_d14_at,known_d14_at,rank_d30,taken_d30_at,known_d30_at
  rank_d90,taken_d90_at,known_d90_at
Every timestamp has an explicit UTC offset. Stage days are launch UTC date + N
calendar days. forecast_at is the same actual day-30 forecast timestamp on all
rows for a launch. baseline_p is the frozen day-30 probability of top-50 presence
on day 90 for that site and query. baseline_at is when this value was frozen.
Use the same baseline model version and geography/device definition throughout.
Blank baseline and timestamp mean unavailable. A rank is a clean site position
1..50, or 51 only if a complete top-50 reading verified absence. Blank rank and
both timestamps mean unobserved. taken is the observation timestamp; known is
when it was available. Shallow, degraded or ambiguous readings must be blank.

Target: probability the site is in the top 50 on the target query on day 90.
Score a query only if every registered query in its family was measured outside
the top 50 on days 14 and 30. This says nothing about intervening days.
Feature: fraction of complete OTHER families in which at least one query showed
the site in the top 50 on each of those days. The visible query may differ
across days. Each family counts once; incomplete families are excluded and
their count is reported. Abstain if no other family is completely measured.

At each forecast, fit on different, earlier sites whose eligible day-90 outcomes
were known strictly before that timestamp. Give each contributing site total
weight one. Start with the frozen baseline p. Fit an intercept b to its residual
y-p, shrunk by one zero-residual site's weight. Fit a slope to centered peer
share and residuals using ridge penalty 0.25 (one site's maximum share variance).
Compare p, clipped p+b, and clipped p+b+slope*(share-training_mean). The intercept-
only comparison tests whether peer information adds beyond baseline calibration.
Fix formula and penalty before using independent outcomes; reuse of inspected
outcomes does not constitute a fresh test. No data is downloaded, sent or stored.

Run: python peer_entry.py launches.csv --as-of 2027-06-01T00:00:00Z
Optional --rows FILE writes the scored and pending predictions for inspection.
Negative Brier differences favor the peer model. Means give each scored site
equal weight. Results on a handful of independent sites are descriptive only.
"""
import argparse
import csv
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

DAYS = (14, 30, 90)
COLUMNS = ["site", "query", "family", "launched_at", "registered_at", "forecast_at",
           "baseline_p", "baseline_at"]
for day in DAYS:
    COLUMNS.extend((f"rank_d{day}", f"taken_d{day}_at", f"known_d{day}_at"))


def timestamp(value):
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.utcoffset() is None:
        raise ValueError("timestamp needs a UTC offset")
    return moment.astimezone(timezone.utc)


@dataclass(frozen=True)
class Reading:
    rank: int
    known: datetime


@dataclass
class Target:
    site: str
    query: str
    family: str
    launch: datetime
    cutoff: datetime
    baseline: float | None
    baseline_at: datetime | None
    readings: dict


def parse_target(raw):
    site, query, family = [raw[key].strip().casefold() for key in ("site", "query", "family")]
    if not all((site, query, family)):
        raise ValueError("site, query and family must be populated")
    launch = timestamp(raw["launched_at"])
    cutoff = timestamp(raw["forecast_at"])
    if timestamp(raw["registered_at"]) > launch:
        raise ValueError("target registered after launch")
    if (cutoff.date() - launch.date()).days != 30:
        raise ValueError("forecast_at must fall on UTC launch day + 30")
    prob = raw["baseline_p"].strip()
    prob_at = raw["baseline_at"].strip()
    if bool(prob) != bool(prob_at):
        raise ValueError("baseline_p and baseline_at must be present or blank together")
    baseline = float(prob) if prob else None
    if baseline is not None and not (0 <= baseline <= 1):
        raise ValueError("baseline_p must be a finite probability")
    readings = {}
    for day in DAYS:
        values = [raw[key].strip() for key in (f"rank_d{day}", f"taken_d{day}_at", f"known_d{day}_at")]
        if not any(values):
            continue
        if not all(values):
            raise ValueError(f"incomplete reading metadata on day {day}")
        rank, taken, known = int(values[0]), timestamp(values[1]), timestamp(values[2])
        if not 1 <= rank <= 51 or known < taken or (taken.date() - launch.date()).days != day:
            raise ValueError(f"invalid position, ordering or observation date on day {day}")
        readings[day] = Reading(rank, known)
    return Target(site, query, family, launch, cutoff, baseline,
                  timestamp(prob_at) if prob_at else None, readings)


def load(path):
    sites = defaultdict(list)
    epochs = {}
    keys = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames or []
        if len(set(fields)) != len(fields) or set(COLUMNS) - set(fields):
            raise ValueError("missing or duplicate column names; see --help for required columns")
        for row in reader:
            try:
                if None in row or any(row[key] is None for key in COLUMNS):
                    raise ValueError("wrong field count")
                target = parse_target(row)
                key = (target.site, target.query)
                if key in keys:
                    raise ValueError("duplicate site and query")
                keys.add(key)
                dates = target.launch, target.cutoff
                if epochs.setdefault(target.site, dates) != dates:
                    raise ValueError("one launch and one cutoff required per site")
                sites[target.site].append(target)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"CSV line {reader.line_num}: {exc}") from exc
    return sites


def family_state(targets):
    visible = {}
    for day in (14, 30):
        ranks = []
        for target in targets:
            reading = target.readings.get(day)
            if reading is None or reading.known > target.cutoff:
                return None
            ranks.append(reading.rank)
        visible[day] = min(ranks) <= 50
    return visible[14], visible[30]


@dataclass
class Cell:
    target: Target
    share: float
    peers_complete: int
    peers_total: int


def make_cells(sites, as_of, counts):
    cells = []
    for targets in sites.values():
        if targets[0].cutoff > as_of:
            counts["target_forecast_after_as_of"] += len(targets)
            continue
        families = defaultdict(list)
        for target in targets:
            families[target.family].append(target)
        states = {key: family_state(group) for key, group in families.items()}
        for family, group in families.items():
            if states[family] is None or any(states[family]):
                reason = "target_family_unmeasured" if states[family] is None else "target_family_seen"
                counts[reason] += len(group)
                continue
            peers = [state for key, state in states.items() if key != family and state is not None]
            for target in group:
                if not peers:
                    counts["no_complete_peer_family"] += 1
                elif target.baseline is None or target.baseline_at > target.cutoff:
                    counts["baseline_missing_or_late"] += 1
                else:
                    cells.append(Cell(target, sum(all(state) for state in peers) / len(peers),
                                      len(peers), len(families) - 1))
    return cells


def observed(cell):
    return float(cell.target.readings[90].rank <= 50)


def fit(cells):
    """Sufficient statistics after equalizing total weights across prior sites."""
    sizes = Counter(cell.target.site for cell in cells)
    site_count = len(sizes)
    if site_count < 2:
        return None
    weights = [1 / sizes[cell.target.site] for cell in cells]
    mean_share = sum(w * c.share for w, c in zip(weights, cells)) / site_count
    residuals = [observed(c) - c.target.baseline for c in cells]
    intercept = sum(w * r for w, r in zip(weights, residuals)) / (site_count + 1)
    variance = sum(w * (c.share - mean_share) ** 2 for w, c in zip(weights, cells))
    cross = sum(w * (c.share - mean_share) * r for w, c, r in zip(weights, cells, residuals))
    return mean_share, intercept, cross / (variance + 0.25)


def clip(p):
    return max(0.0, min(1.0, p))


def summarize(rows):
    scored = [r for r in rows if r["outcome"] is not None]
    grouped = defaultdict(list)
    for row in scored:
        grouped[row["site"]].append(row)
    result = {"scored_sites": len(grouped), "scored_queries": len(scored),
              "observed_in_top50": sum(int(r["outcome"]) for r in scored),
              "scored_with_incomplete_peers": sum(r["peers_complete"] < r["peers_total"] for r in scored)}
    if not grouped:
        result["brier_equal_site_weight"] = None
        return result
    brier = {}
    for model in ("baseline_p", "intercept_only_p", "peer_p"):
        site_scores = [sum((r[model] - r["outcome"]) ** 2 for r in group) / len(group)
                       for group in grouped.values()]
        brier[model] = sum(site_scores) / len(grouped)
    result["brier_equal_site_weight"] = brier
    result["peer_minus_frozen_brier"] = brier["peer_p"] - brier["baseline_p"]
    result["peer_minus_intercept_only_brier"] = brier["peer_p"] - brier["intercept_only_p"]
    return result


def run(sites, as_of):
    counts = Counter()
    cells = make_cells(sites, as_of, counts)
    groups = defaultdict(list)
    for cell in cells:
        groups[(cell.target.site, cell.target.cutoff)].append(cell)
    predictions = []
    for (site, cutoff), group in sorted(groups.items()):
        train = [c for c in cells if c.target.site != site and c.target.cutoff < cutoff
                 and 90 in c.target.readings and c.target.readings[90].known < cutoff]
        params = fit(train)
        if params is None:
            counts["fewer_than_two_mature_training_sites"] += len(group)
            continue
        center, intercept, slope = params
        nsites = len({c.target.site for c in train})
        for cell in group:
            t = cell.target
            adjusted = t.baseline + intercept
            prediction = clip(adjusted + slope * (cell.share - center))
            outcome = t.readings.get(90)
            y = observed(cell) if outcome and outcome.known <= as_of else None
            counts["predicted_pending" if y is None else "predicted_scored"] += 1
            predictions.append({"site": site, "query": t.query, "family": t.family, "forecast_at": cutoff.isoformat(),
                                "peer_share": cell.share, "peers_complete": cell.peers_complete,
                                "peers_total": cell.peers_total, "train_sites": nsites, "train_queries": len(train),
                                "baseline_p": t.baseline, "intercept_only_p": clip(adjusted),
                                "peer_p": prediction, "outcome": y})
    result = {"evaluation_as_of": as_of.isoformat(), "registered_sites": len(sites),
              "registered_queries": sum(map(len, sites.values())), "query_disposition": dict(sorted(counts.items())),
              "paired_scores": summarize(predictions)}
    return result, predictions


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--as-of", required=True, help="UTC-offset timestamp through which outcomes may be graded")
    parser.add_argument("--rows", type=Path, help="optional new CSV of individual predictions")
    args = parser.parse_args()
    try:
        result, rows = run(load(args.csv), timestamp(args.as_of))
        if args.rows is not None:
            fields = ["site", "query", "family", "forecast_at", "peer_share", "peers_complete", "peers_total",
                      "train_sites", "train_queries", "baseline_p", "intercept_only_p", "peer_p", "outcome"]
            with args.rows.open("x", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
