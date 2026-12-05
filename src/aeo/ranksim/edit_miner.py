"""SERP edit candidate miner: detects climbers/droppers, matched controls, and confounders.

Reads historical SERP rows (or DataForSEO panels under ``data/forecast/cache/panel_labs``
or ``data/forecast/cache/panel``), filters out excluded client sites and un-repaired
post-poison-cutoff snapshots (per ``PLAN_AUDIT.md`` E3), pairs consecutive monthly
snapshots (20-65 day gap), matches 1:1 flat controls per (search, M -> M+1), computes
domain-wide median rank delta across other searches, and tags Google ranking update
windows using ``aeo.ranksim.forecast.sources.updates.overlaps``.
"""

from __future__ import annotations

import gzip
import json
import math
import random
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence

import pandas as pd
import pyarrow.parquet as pq

from aeo.crawl.urls import domain_of, normalize_url
from aeo.ranksim.forecast.asof import as_date
from aeo.ranksim.forecast.config import EXCLUDED_SITES
from aeo.ranksim.forecast.sources import updates as ranking_updates
from aeo.ranksim.site_history import site_key

ABSENT_RANK = 21.0
TOP_CUTOFF = 20
DEFAULT_MIN_GAP_DAYS = 20
DEFAULT_MAX_GAP_DAYS = 65
PAGE_SPECIFIC_EXCESS_THRESHOLD = 2.5


@dataclass
class MoverCandidate:
    """One candidate URL transition between consecutive monthly snapshots (t1_date -> t2_date)."""

    url: str
    domain: str
    search: str
    niche: str
    t1_date: str
    t2_date: str
    rank_before: float
    rank_after: float
    rank_delta: float  # rank_before - rank_after; positive = improved
    domain_median_delta: float
    in_core_update_window: bool
    is_control: bool
    priority_score: float


def _is_excluded(domain: str | None, url: str | None) -> bool:
    for raw in (domain, url):
        text = str(raw or "").strip().lower()
        if not text:
            continue
        host = domain_of(text) if ("://" in text or "/" in text) else text.lstrip(".")
        if host.startswith("www."):
            host = host[4:]
        if host in EXCLUDED_SITES or site_key(host) in EXCLUDED_SITES:
            return True
        if any(host.endswith("." + excl) for excl in EXCLUDED_SITES):
            return True
    return False


def _norm_url_key(url: str) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        return normalize_url(raw)
    except ValueError:
        return raw


def _norm_domain(domain: str | None, url: str) -> str:
    raw = str(domain or "").strip().lower()
    if raw:
        if "://" in raw or "/" in raw:
            raw = domain_of(raw)
        if raw.startswith("www."):
            raw = raw[4:]
        return raw
    return domain_of(url)


def _norm_date_str(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    try:
        return as_date(value).isoformat()
    except (ValueError, TypeError):
        return None


def _is_repaired(row: Mapping[str, Any]) -> bool:
    if "repaired" in row and row["repaired"] is not None:
        val = row["repaired"]
        if isinstance(val, float) and math.isnan(val):
            return False
        return bool(val)
    if "poison_risk" in row and row["poison_risk"] is not None:
        val = row["poison_risk"]
        if isinstance(val, float) and math.isnan(val):
            return False
        return not bool(val)
    return False


def _pair_monthly_snapshots(dates_iso: list[str]) -> list[tuple[str, str]]:
    """Pair consecutive monthly snapshots (M, M+1) with gap in [20, 65] days."""
    if len(dates_iso) < 2:
        return []
    parsed = [date.fromisoformat(d) for d in dates_iso]
    pairs: list[tuple[str, str]] = []
    i = 0
    while i < len(parsed) - 1:
        picked_j: int | None = None
        for j in range(i + 1, len(parsed)):
            gap = (parsed[j] - parsed[i]).days
            if gap < DEFAULT_MIN_GAP_DAYS:
                continue
            if gap <= DEFAULT_MAX_GAP_DAYS:
                picked_j = j
            break
        if picked_j is not None:
            pairs.append((dates_iso[i], dates_iso[picked_j]))
            i = picked_j
        else:
            i += 1
    return pairs


def _same_monthly_window(a_t1: str, a_t2: str, b_t1: str, b_t2: str) -> bool:
    """True when two transitions belong to the same (M, M+1) snapshot pair."""
    if (a_t1[:7], a_t2[:7]) == (b_t1[:7], b_t2[:7]):
        return True
    d1_a, d2_a = date.fromisoformat(a_t1), date.fromisoformat(a_t2)
    d1_b, d2_b = date.fromisoformat(b_t1), date.fromisoformat(b_t2)
    return abs((d1_a - d1_b).days) <= 10 and abs((d2_a - d2_b).days) <= 10


def _priority_score(
    *,
    rank_delta: float,
    domain_median_delta: float,
    in_core_update_window: bool,
    is_control: bool,
) -> float:
    excess = abs(rank_delta - domain_median_delta)
    if is_control:
        base = 20.0 if not in_core_update_window else 0.0
        # Keep controls strictly below movers while still preferring clean windows.
        return round(base + min(excess, 10.0) / 10.0, 6)
    is_page_specific = excess >= PAGE_SPECIFIC_EXCESS_THRESHOLD
    if not in_core_update_window and is_page_specific:
        tier = 300.0
    elif not in_core_update_window:
        tier = 200.0
    elif is_page_specific:
        tier = 100.0
    else:
        tier = 50.0
    return round(tier + excess + 0.01 * abs(rank_delta), 6)


def detect_movers_and_controls(
    rows: Sequence[dict[str, Any]],
    *,
    min_move: float = 3.0,
    control_max_move: float = 1.0,
    seed: int = 20261204,
    poison_cutoff_date: str = "2026-09-13",
) -> list[MoverCandidate]:
    """Detect movers and 1:1 matched flat controls across consecutive monthly SERPs."""
    cutoff_iso = as_date(poison_cutoff_date).isoformat()

    # search -> observed_date -> url_key -> (position, raw_url, domain, niche)
    snapshots: dict[str, dict[str, dict[str, tuple[float, str, str, str]]]] = defaultdict(
        lambda: defaultdict(dict)
    )

    for row in rows:
        if not isinstance(row, Mapping):
            continue
        url = str(row.get("url") or "").strip()
        raw_domain = row.get("domain")
        if not url or _is_excluded(str(raw_domain or ""), url):
            continue
        search = str(row.get("search") or row.get("keyword") or "").strip()
        if not search:
            continue
        obs_date = _norm_date_str(row.get("observed_date") or row.get("snapshot_date"))
        if not obs_date:
            continue
        if obs_date >= cutoff_iso and not _is_repaired(row):
            continue
        pos_raw = row.get("position") if row.get("position") is not None else row.get("rank")
        if pos_raw is None:
            continue
        try:
            pos = float(pos_raw)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(pos) or pos <= 0:
            continue

        domain = _norm_domain(str(raw_domain or ""), url)
        if not domain or _is_excluded(domain, url):
            continue
        niche = str(row.get("niche") or row.get("locale") or "").strip()
        ukey = _norm_url_key(url)
        if not ukey:
            continue

        existing = snapshots[search][obs_date].get(ukey)
        if existing is None or pos < existing[0]:
            snapshots[search][obs_date][ukey] = (pos, url, domain, niche)

    # First pass: pair monthly snapshots per search and gather all observed transitions & domain deltas.
    # transition_records: (search, t1_date, t2_date) -> list of URL transition dicts
    transition_records: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    # domain_deltas_by_transition: (search, t1_date, t2_date, site) -> float delta on that search
    domain_deltas_by_transition: dict[tuple[str, str, str], dict[str, float]] = {}

    for search in sorted(snapshots):
        date_map = snapshots[search]
        ordered_dates = sorted(date_map)
        for t1_date, t2_date in _pair_monthly_snapshots(ordered_dates):
            snap1 = date_map[t1_date]
            snap2 = date_map[t2_date]
            all_keys = sorted(set(snap1) | set(snap2))

            records_here: list[dict[str, Any]] = []
            by_site_deltas: dict[str, list[float]] = defaultdict(list)

            for ukey in all_keys:
                e1 = snap1.get(ukey)
                e2 = snap2.get(ukey)
                r1 = e1[0] if e1 is not None else None
                r2 = e2[0] if e2 is not None else None

                if r1 is not None and r2 is not None:
                    rank_before = r1
                    rank_after = r2
                    both_present = True
                elif r1 is not None and r2 is None:
                    if r1 > TOP_CUTOFF:
                        # Outside top-20 before and absent after -> not a top-20 mover
                        continue
                    rank_before = r1
                    rank_after = ABSENT_RANK
                    both_present = False
                elif r1 is None and r2 is not None:
                    if r2 > TOP_CUTOFF:
                        # Absent before and outside top-20 after -> not a top-20 mover
                        continue
                    rank_before = ABSENT_RANK
                    rank_after = r2
                    both_present = False
                else:  # pragma: no cover
                    continue

                ref = e2 if e2 is not None else e1
                assert ref is not None
                _, raw_url, domain, niche = ref
                if not niche and e1 is not None:
                    niche = e1[3]
                rank_delta = rank_before - rank_after
                top10_entry_or_exit = (rank_before <= 10.0 < rank_after) or (
                    rank_after <= 10.0 < rank_before
                )
                is_mover = abs(rank_delta) >= min_move or top10_entry_or_exit
                site = site_key(domain) or domain

                by_site_deltas[site].append(rank_delta)
                records_here.append(
                    {
                        "ukey": ukey,
                        "url": raw_url,
                        "domain": domain,
                        "site": site,
                        "search": search,
                        "niche": niche,
                        "t1_date": t1_date,
                        "t2_date": t2_date,
                        "rank_before": rank_before,
                        "rank_after": rank_after,
                        "rank_delta": rank_delta,
                        "both_present": both_present,
                        "is_mover": is_mover,
                    }
                )

            key = (search, t1_date, t2_date)
            transition_records[key] = records_here
            domain_deltas_by_transition[key] = {
                site: float(statistics.median(deltas))
                for site, deltas in by_site_deltas.items()
            }

    # Index domain deltas by site for fast lookup of *other* searches in the same (M, M+1).
    site_search_deltas: dict[str, list[tuple[str, str, str, float]]] = defaultdict(list)
    for (search, t1_date, t2_date), site_map in domain_deltas_by_transition.items():
        for site, delta in site_map.items():
            site_search_deltas[site].append((search, t1_date, t2_date, delta))

    overlap_cache: dict[tuple[str, str], bool] = {}

    def _in_update_window(t1_date: str, t2_date: str) -> bool:
        pair = (t1_date, t2_date)
        if pair not in overlap_cache:
            overlap_cache[pair] = bool(ranking_updates.overlaps(t1_date, t2_date))
        return overlap_cache[pair]

    rng = random.Random(seed)
    candidates: list[MoverCandidate] = []

    for key in sorted(transition_records):
        search, t1_date, t2_date = key
        records_here = transition_records[key]
        movers_here = [rec for rec in records_here if rec["is_mover"]]
        if not movers_here:
            continue

        controls_pool = [
            rec
            for rec in records_here
            if (not rec["is_mover"])
            and rec["both_present"]
            and abs(rec["rank_delta"]) <= control_max_move
        ]
        controls_pool.sort(key=lambda rec: (rec["url"], rec["domain"]))
        k = min(len(movers_here), len(controls_pool))
        sampled_controls = rng.sample(controls_pool, k) if k > 0 else []

        in_update = _in_update_window(t1_date, t2_date)

        selected: list[tuple[dict[str, Any], bool]] = [
            (rec, False) for rec in movers_here
        ] + [(rec, True) for rec in sampled_controls]

        for rec, is_control in selected:
            other_deltas = [
                delta
                for o_search, o_t1, o_t2, delta in site_search_deltas.get(rec["site"], ())
                if o_search != search and _same_monthly_window(t1_date, t2_date, o_t1, o_t2)
            ]
            domain_med = float(statistics.median(other_deltas)) if other_deltas else 0.0
            prio = _priority_score(
                rank_delta=rec["rank_delta"],
                domain_median_delta=domain_med,
                in_core_update_window=in_update,
                is_control=is_control,
            )
            candidates.append(
                MoverCandidate(
                    url=rec["url"],
                    domain=rec["domain"],
                    search=rec["search"],
                    niche=rec["niche"],
                    t1_date=rec["t1_date"],
                    t2_date=rec["t2_date"],
                    rank_before=float(rec["rank_before"]),
                    rank_after=float(rec["rank_after"]),
                    rank_delta=float(rec["rank_delta"]),
                    domain_median_delta=domain_med,
                    in_core_update_window=in_update,
                    is_control=is_control,
                    priority_score=prio,
                )
            )

    candidates.sort(
        key=lambda c: (
            -c.priority_score,
            c.is_control,
            c.in_core_update_window,
            c.search,
            c.t1_date,
            c.t2_date,
            c.url,
        )
    )
    return candidates


def _normalize_loaded_row(raw: Mapping[str, Any]) -> dict[str, Any] | None:
    url = str(raw.get("url") or "").strip()
    search = str(raw.get("search") or raw.get("keyword") or "").strip()
    if not url or not search:
        return None
    obs_raw = raw.get("observed_date") or raw.get("snapshot_date") or raw.get("snapshot_time")
    obs_date = _norm_date_str(obs_raw)
    if not obs_date:
        return None
    pos_raw = raw.get("position") if raw.get("position") is not None else raw.get("rank")
    if pos_raw is None:
        return None
    try:
        pos_val = float(pos_raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(pos_val) or pos_val <= 0:
        return None
    domain = _norm_domain(
        str(raw.get("domain") or raw.get("site") or "").strip(),
        url,
    )
    if not domain or _is_excluded(domain, url):
        return None
    niche = str(raw.get("niche") or raw.get("locale") or "").strip()
    repaired = _is_repaired(raw)
    return {
        "search": search,
        "niche": niche,
        "observed_date": obs_date,
        "position": int(pos_val) if pos_val.is_integer() else pos_val,
        "url": url,
        "domain": domain,
        "repaired": repaired,
    }


def _load_parquet_rows(path: Path) -> list[dict[str, Any]]:
    schema_names = set(pq.read_schema(path).names)
    wanted = [
        name
        for name in (
            "search",
            "keyword",
            "niche",
            "locale",
            "observed_date",
            "snapshot_date",
            "snapshot_time",
            "position",
            "rank",
            "url",
            "domain",
            "site",
            "repaired",
            "poison_risk",
            "poison_window",
        )
        if name in schema_names
    ]
    if not wanted:
        return []
    frame = pq.read_table(path, columns=wanted).to_pandas()
    if "poison_window" in frame.columns and "poison_risk" not in frame.columns:
        frame["poison_risk"] = frame["poison_window"]
    out: list[dict[str, Any]] = []
    for row in frame.to_dict("records"):
        norm = _normalize_loaded_row(row)
        if norm is not None:
            out.append(norm)
    return out


def _load_jsonl_rows(path: Path) -> list[dict[str, Any]]:
    opener = gzip.open if path.name.endswith(".gz") else open
    out: list[dict[str, Any]] = []
    with opener(path, "rt", encoding="utf-8") as handle:  # type: ignore[operator]
        for line in handle:
            text = line.strip()
            if not text:
                continue
            try:
                obj = json.loads(text)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, Mapping):
                continue
            norm = _normalize_loaded_row(obj)
            if norm is not None:
                out.append(norm)
    return out


def load_serp_history_from_panel(panel_dir: Path | str) -> list[dict[str, Any]]:
    """Load historical SERP rows from parquet or jsonl files under ``panel_dir``."""
    base = Path(panel_dir)
    if not base.exists():
        return []
    rows: list[dict[str, Any]] = []
    parquet_files = sorted(base.rglob("*.parquet"))
    jsonl_files = sorted(list(base.rglob("*.jsonl")) + list(base.rglob("*.jsonl.gz")))
    for path in parquet_files:
        rows.extend(_load_parquet_rows(path))
    for path in jsonl_files:
        rows.extend(_load_jsonl_rows(path))
    return rows
