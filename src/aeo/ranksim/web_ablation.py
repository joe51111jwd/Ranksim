"""Reproducible Category Web & authority feature-tier ablation harness.

Compares cumulative feature tiers (`tier0_baseline` -> `tier1_embeddings` ->
`tier2_category_web` -> `tier3_authority_llm`) using LightGBM `lambdarank` with
exponential recency weighting `0.5 ** (age_days / 75.0) * consensus_weight`.

Runs BOTH:
1. Query-grouped K-fold CV (never splitting a query across train/val).
2. Niche-disjoint CV (leave-one-niche-out when >= 2 niches are present).

Observed positions are REAL (or SYNTHETIC when fixtures say so); CV rankings and
lift metrics are PREDICTED. Sites in `EXCLUDED_SITES` (`smartcrewhq.com`) are
strictly excluded from all training and evaluation.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit

import numpy as np

from aeo.ranksim.forecast.config import EXCLUDED_SITES
from aeo.ranksim.metrics import mean_metric, ndcg_at_k, spearman
from aeo.ranksim.site_history import site_key

TIER0_FEATURES: tuple[str, ...] = (
    "bm25f",
    "bm25_title",
    "bm25_h1",
    "bm25_headings",
    "bm25_body",
    "word_count",
    "table_count",
    "has_faq",
    "freshness",
    "topic_coverage",
)

TIER1_ADDED: tuple[str, ...] = ("embedding_cosine",)
TIER1_FEATURES: tuple[str, ...] = TIER0_FEATURES + TIER1_ADDED

TIER2_ADDED: tuple[str, ...] = (
    "cat_internal_pagerank",
    "cat_cross_domain_inlinks",
    "cat_anchor_bm25",
    "site_focus",
    "site_radius",
    "category_cluster_coverage",
    "link_depth",
    "orphan",
    "cannibalization_score",
    "domain_archetype_code",
    "cc_log_pagerank",
    "cc_log_hc",
)
TIER2_FEATURES: tuple[str, ...] = TIER1_FEATURES + TIER2_ADDED

TIER3_ADDED: tuple[str, ...] = (
    "dfs_backlink_rank",
    "llm_relevance",
)
TIER3_FEATURES: tuple[str, ...] = TIER2_FEATURES + TIER3_ADDED

TIER_ORDER: tuple[str, ...] = (
    "tier0_baseline",
    "tier1_embeddings",
    "tier2_category_web",
    "tier3_authority_llm",
)

FEATURE_TIERS: dict[str, tuple[str, ...]] = {
    "tier0_baseline": TIER0_FEATURES,
    "tier1_embeddings": TIER1_FEATURES,
    "tier2_category_web": TIER2_FEATURES,
    "tier3_authority_llm": TIER3_FEATURES,
}

RECENCY_HALF_LIFE_DAYS = 75.0
DEFAULT_MIN_PAIRWISE_LIFT = 0.005
DEFAULT_SEED = 42


def _extract_host(value: Any) -> str:
    text = str(value or "").strip().lower()
    if not text:
        return ""
    if "://" in text:
        host = (urlsplit(text).hostname or "").lower()
    else:
        host = text.split("/", 1)[0].split(":", 1)[0].strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host.strip(".")


def is_excluded_example(example: Mapping[str, Any]) -> bool:
    """True when an example's domain, url, or site belongs to `EXCLUDED_SITES`."""
    for key in ("domain", "url", "site"):
        val = example.get(key)
        if not val:
            continue
        host = _extract_host(val)
        if not host:
            continue
        if host in EXCLUDED_SITES or site_key(host) in EXCLUDED_SITES:
            return True
        if any(host == excl or host.endswith("." + excl) for excl in EXCLUDED_SITES):
            return True
    return False


def _to_finite_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, str):
        stripped = value.strip().lower()
        if not stripped or stripped in {"none", "null", "nan", "inf", "-inf", "+inf"}:
            return None
        if stripped == "true":
            return 1.0
        if stripped == "false":
            return 0.0
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return num


def _to_float_or_nan(value: Any) -> float:
    parsed = _to_finite_float(value)
    return float("nan") if parsed is None else parsed


def compute_example_weight(example: Mapping[str, Any]) -> float:
    """Compute sample weight `0.5 ** (age_days / 75.0) * consensus_weight`."""
    raw_age = _to_finite_float(example.get("age_days"))
    age_days = max(0.0, raw_age) if raw_age is not None else 0.0
    recency_weight = 0.5 ** (age_days / RECENCY_HALF_LIFE_DAYS)

    raw_consensus = _to_finite_float(example.get("consensus_weight"))
    consensus_weight = max(0.0, raw_consensus) if raw_consensus is not None else 1.0
    return float(recency_weight * consensus_weight)


_ARCHETYPE_CODES: dict[str, float] = {
    "vendor": 0.0,
    "local_service": 1.0,
    "editorial": 2.0,
    "directory": 3.0,
    "forum": 4.0,
}


def _extract_feature_value(feats: Mapping[str, Any], name: str) -> float:
    if name in feats:
        return _to_float_or_nan(feats[name])
    if name == "domain_archetype_code":
        raw_arch = feats.get("domain_archetype")
        if raw_arch is not None:
            code = _ARCHETYPE_CODES.get(str(raw_arch).strip().lower())
            if code is not None:
                return code
    return float("nan")


def _extract_feature_matrix(
    rows: Sequence[Mapping[str, Any]],
    feature_names: Sequence[str],
) -> np.ndarray:
    matrix = np.full((len(rows), len(feature_names)), np.nan, dtype=np.float64)
    for row_idx, row in enumerate(rows):
        feats = row.get("features") or {}
        for col_idx, name in enumerate(feature_names):
            matrix[row_idx, col_idx] = _extract_feature_value(feats, name)
    return matrix


def _relevance_gain(position: float) -> float:
    if position <= 0 or position >= 11:
        return 0.0
    return float(11.0 - position)


def _training_labels(positions: Sequence[float]) -> tuple[np.ndarray, list[int]]:
    max_pos = max(positions) if positions else 10.0
    if max_pos <= 10.0:
        labels = [int(max(0, min(10, round(11.0 - pos)))) for pos in positions]
        return np.asarray(labels, dtype=np.int32), list(range(11))
    if max_pos <= 100.0:
        ceil_pos = int(math.ceil(max_pos))
        labels = [int(max(0, min(ceil_pos, round(max_pos + 1.0 - pos)))) for pos in positions]
        return np.asarray(labels, dtype=np.int32), list(range(ceil_pos + 2))
    span = max(1.0, max_pos - 1.0)
    labels = [int(max(0, min(100, round(100.0 * (max_pos - pos) / span)))) for pos in positions]
    return np.asarray(labels, dtype=np.int32), list(range(102))


def _prepare_rows(examples: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], int, int]:
    """Normalize input examples, excluding `EXCLUDED_SITES` and invalid positions."""
    n_excluded = 0
    n_invalid = 0
    cleaned: list[dict[str, Any]] = []
    for idx, ex in enumerate(examples):
        if is_excluded_example(ex):
            n_excluded += 1
            continue
        pos = _to_finite_float(ex.get("position"))
        query = str(ex.get("query") or "").strip()
        if pos is None or pos <= 0.0 or not query:
            n_invalid += 1
            continue
        niche = str(ex.get("niche") or "").strip() or "default"
        url = str(ex.get("url") or "").strip()
        domain = str(ex.get("domain") or "").strip() or _extract_host(url)
        feats = dict(ex.get("features") or {})
        raw_age = _to_finite_float(ex.get("age_days"))
        age_bucket = round(max(0.0, raw_age), 3) if raw_age is not None else 0.0
        snap_tag = str(ex.get("snapshot_date") or ex.get("day") or "").strip()
        cleaned.append(
            {
                "_idx": idx,
                "query": query,
                "niche": niche,
                "url": url,
                "domain": domain,
                "position": float(pos),
                "features": feats,
                "weight": compute_example_weight(ex),
                "age_bucket": age_bucket,
                "snap_tag": snap_tag,
            }
        )

    # Assign ranking list key: normally `query`, or `(query, snap_tag/age_bucket)` when
    # the same query appears across multiple snapshots (repeated URLs or explicit snapshot_date).
    urls_by_query: dict[str, list[str]] = defaultdict(list)
    has_snap_tag: dict[str, set[str]] = defaultdict(set)
    for row in cleaned:
        urls_by_query[row["query"]].append(row["url"])
        if row["snap_tag"]:
            has_snap_tag[row["query"]].add(row["snap_tag"])

    multi_snap_queries = {
        q
        for q, urls in urls_by_query.items()
        if (len(urls) != len(set(urls)) and len(set(urls)) > 0) or len(has_snap_tag[q]) > 1
    }
    for row in cleaned:
        q = row["query"]
        if q in multi_snap_queries:
            sub = row["snap_tag"] if row["snap_tag"] else f"age={row['age_bucket']}"
            row["group_key"] = f"{q}\0{sub}"
        else:
            row["group_key"] = q

    # Keep only ranking groups with >= 2 rows.
    by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in cleaned:
        by_group[row["group_key"]].append(row)
    usable = [row for grp_rows in by_group.values() if len(grp_rows) >= 2 for row in grp_rows]
    return usable, n_excluded, n_invalid


def _fit_and_predict_lambdarank(
    train_rows: Sequence[dict[str, Any]],
    val_rows: Sequence[dict[str, Any]],
    feature_names: Sequence[str],
    *,
    num_boost_round: int = 60,
    seed: int = DEFAULT_SEED,
) -> list[float]:
    import lightgbm as lgb

    ordered = sorted(train_rows, key=lambda r: (r["group_key"], r["position"], r["url"], r["_idx"]))
    groups: list[int] = []
    cur_key: str | None = None
    count = 0
    for row in ordered:
        if row["group_key"] != cur_key:
            if count:
                groups.append(count)
            cur_key = row["group_key"]
            count = 1
        else:
            count += 1
    if count:
        groups.append(count)

    X_train = _extract_feature_matrix(ordered, feature_names)
    y_train, label_gain = _training_labels([r["position"] for r in ordered])
    weights = np.asarray([r["weight"] for r in ordered], dtype=np.float64)
    if float(np.sum(weights)) <= 0.0:
        weights = np.ones(len(ordered), dtype=np.float64)

    ds = lgb.Dataset(
        X_train,
        label=y_train,
        group=groups,
        weight=weights,
        feature_name=list(feature_names),
        free_raw_data=False,
    )
    params = {
        "objective": "lambdarank",
        "metric": "ndcg",
        "max_depth": 3,
        "num_leaves": 7,
        "learning_rate": 0.06,
        "min_data_in_leaf": min(15, max(2, len(ordered) // 20)),
        "lambda_l2": 2.0,
        "feature_fraction": 1.0,
        "label_gain": label_gain,
        "verbosity": -1,
        "num_threads": 1,
        "deterministic": True,
        "force_col_wise": True,
        "seed": int(seed),
        "feature_fraction_seed": int(seed),
        "bagging_seed": int(seed),
    }
    booster = lgb.train(params, ds, num_boost_round=num_boost_round)

    X_val = _extract_feature_matrix(val_rows, feature_names)
    preds = booster.predict(X_val, num_threads=1)
    return [float(val) for val in preds]


def _score_groups(group_entries: Sequence[tuple[list[dict[str, Any]], list[float]]]) -> dict[str, Any]:
    pair_correct = 0
    pair_wrong = 0
    pair_ties = 0
    ndcgs: list[float | None] = []
    spearmans: list[float | None] = []
    top3_hits: list[float] = []
    queries_seen: set[str] = set()

    for rows, scores in group_entries:
        if len(rows) < 2:
            continue
        positions = [row["position"] for row in rows]
        has_pair = False
        for i in range(len(rows)):
            for j in range(len(rows)):
                if positions[i] >= positions[j]:
                    continue
                has_pair = True
                if scores[i] > scores[j]:
                    pair_correct += 1
                elif scores[i] < scores[j]:
                    pair_wrong += 1
                else:
                    pair_ties += 1
        if not has_pair:
            continue

        queries_seen.add(rows[0]["query"])
        order = sorted(
            range(len(rows)),
            key=lambda idx: (-scores[idx], rows[idx]["url"], idx),
        )
        ranked_ids = [str(idx) for idx in order]
        gains = {str(idx): _relevance_gain(positions[idx]) for idx in range(len(rows))}
        ndcgs.append(ndcg_at_k(ranked_ids, gains, k=10))
        spearmans.append(spearman(list(scores), positions))
        gold = min(range(len(rows)), key=lambda idx: (positions[idx], idx))
        top3_hits.append(1.0 if gold in order[:3] else 0.0)

    pair_total = pair_correct + pair_wrong + pair_ties
    return {
        "pairwise_accuracy": (pair_correct / pair_total) if pair_total > 0 else None,
        "ndcg_at_10": mean_metric(ndcgs),
        "spearman": mean_metric(spearmans),
        "top3_hit_rate": (sum(top3_hits) / len(top3_hits)) if top3_hits else None,
        "n_queries": len(queries_seen),
        "n_groups": len(top3_hits),
        "n_pairs": pair_total,
        "n_correct": pair_correct,
        "n_wrong": pair_wrong,
        "n_ties": pair_ties,
    }


def _evaluate_query_cv(
    usable_rows: Sequence[dict[str, Any]],
    feature_names: Sequence[str],
    *,
    n_folds: int,
    seed: int,
) -> dict[str, Any]:
    queries = sorted({row["query"] for row in usable_rows})
    fold_count = min(max(2, n_folds), len(queries))
    folds: list[set[str]] = [set() for _ in range(fold_count)]
    for idx, query in enumerate(queries):
        folds[idx % fold_count].add(query)

    scored_groups: list[tuple[list[dict[str, Any]], list[float]]] = []
    for val_queries in folds:
        train_rows = [r for r in usable_rows if r["query"] not in val_queries]
        val_rows = [r for r in usable_rows if r["query"] in val_queries]
        if len({r["group_key"] for r in train_rows}) < 1 or not val_rows:
            continue
        preds = _fit_and_predict_lambdarank(train_rows, val_rows, feature_names, seed=seed)
        by_group: dict[str, tuple[list[dict[str, Any]], list[float]]] = defaultdict(lambda: ([], []))
        for row, score in zip(val_rows, preds):
            grp_rows, grp_scores = by_group[row["group_key"]]
            grp_rows.append(row)
            grp_scores.append(score)
        scored_groups.extend(by_group.values())

    metrics = _score_groups(scored_groups)
    metrics["n_folds"] = fold_count
    return metrics


def _evaluate_niche_cv(
    usable_rows: Sequence[dict[str, Any]],
    feature_names: Sequence[str],
    *,
    seed: int,
) -> dict[str, Any]:
    niches = sorted({row["niche"] for row in usable_rows})
    if len(niches) < 2:
        return {
            "available": False,
            "n_niches": len(niches),
            "pairwise_accuracy": None,
            "ndcg_at_10": None,
            "spearman": None,
            "top3_hit_rate": None,
            "n_queries": 0,
            "n_groups": 0,
            "n_pairs": 0,
            "per_niche": {},
            "note": "Niche-disjoint CV requires at least 2 niches.",
        }

    all_groups: list[tuple[list[dict[str, Any]], list[float]]] = []
    per_niche: dict[str, dict[str, Any]] = {}

    for heldout_niche in niches:
        val_rows = [r for r in usable_rows if r["niche"] == heldout_niche]
        heldout_queries = {r["query"] for r in val_rows}
        train_rows = [
            r
            for r in usable_rows
            if r["niche"] != heldout_niche and r["query"] not in heldout_queries
        ]
        if len({r["group_key"] for r in train_rows}) < 1 or not val_rows:
            continue
        preds = _fit_and_predict_lambdarank(train_rows, val_rows, feature_names, seed=seed)
        by_group: dict[str, tuple[list[dict[str, Any]], list[float]]] = defaultdict(lambda: ([], []))
        for row, score in zip(val_rows, preds):
            grp_rows, grp_scores = by_group[row["group_key"]]
            grp_rows.append(row)
            grp_scores.append(score)
        niche_groups = list(by_group.values())
        all_groups.extend(niche_groups)
        per_niche[heldout_niche] = _score_groups(niche_groups)

    summary = _score_groups(all_groups)
    summary["available"] = summary["n_pairs"] > 0
    summary["n_niches"] = len(niches)
    summary["per_niche"] = per_niche
    return summary


def _feature_coverage(
    rows: Sequence[Mapping[str, Any]],
    feature_names: Sequence[str],
) -> dict[str, float]:
    n = len(rows)
    if n == 0:
        return {name: 0.0 for name in feature_names}
    coverage: dict[str, float] = {}
    for name in feature_names:
        present = sum(
            1
            for row in rows
            if math.isfinite(_extract_feature_value(row.get("features") or {}, name))
        )
        coverage[name] = present / n
    return coverage


def run_ablation_suite(
    examples: Sequence[Mapping[str, Any]],
    *,
    n_folds: int = 5,
    min_pairwise_lift: float = DEFAULT_MIN_PAIRWISE_LIFT,
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    """Run reproducible feature-tier ablation across query-grouped K-fold CV and
    leave-one-niche-out CV with recency-weighted LightGBM `lambdarank`.
    """
    usable_rows, n_excluded, n_invalid = _prepare_rows(examples)
    usable_queries = sorted({row["query"] for row in usable_rows})
    niches = sorted({row["niche"] for row in usable_rows})

    if len(usable_queries) < 2:
        return {
            "measured": False,
            "label": "PREDICTED",
            "n_input": len(examples),
            "n_excluded_site": n_excluded,
            "n_invalid": n_invalid,
            "n_usable": len(usable_rows),
            "n_queries": len(usable_queries),
            "n_niches": len(niches),
            "niches": niches,
            "tiers": {},
            "recommended_tier": None,
            "kept_tiers": [],
            "note": (
                f"NOT MEASURED: need at least 2 usable queries (>= 2 URLs each) "
                f"after excluding EXCLUDED_SITES; found {len(usable_queries)}."
            ),
        }

    tiers_report: dict[str, dict[str, Any]] = {}
    best_kept_tier: str | None = None
    kept_tiers: list[str] = []
    baseline_q_pw: float | None = None
    baseline_n_pw: float | None = None
    prev_kept_q_pw: float | None = None
    prev_kept_n_pw: float | None = None

    added_by_tier: dict[str, tuple[str, ...]] = {
        "tier0_baseline": TIER0_FEATURES,
        "tier1_embeddings": TIER1_ADDED,
        "tier2_category_web": TIER2_ADDED,
        "tier3_authority_llm": TIER3_ADDED,
    }

    for tier_name in TIER_ORDER:
        feat_names = FEATURE_TIERS[tier_name]
        query_cv = _evaluate_query_cv(usable_rows, feat_names, n_folds=n_folds, seed=seed)
        niche_cv = _evaluate_niche_cv(usable_rows, feat_names, seed=seed)
        q_pw = query_cv["pairwise_accuracy"]
        n_pw = niche_cv["pairwise_accuracy"] if niche_cv.get("available") else None

        if tier_name == "tier0_baseline":
            baseline_q_pw = q_pw
            baseline_n_pw = n_pw
            keep_tier = q_pw is not None
            keep_reason = "Baseline tier." if keep_tier else "Baseline could not score any pairs."
            delta_vs_base_q = 0.0 if q_pw is not None else None
            delta_vs_base_n = 0.0 if n_pw is not None else None
            delta_vs_prev_q = 0.0 if q_pw is not None else None
            delta_vs_prev_n = 0.0 if n_pw is not None else None
        else:
            delta_vs_base_q = (q_pw - baseline_q_pw) if (q_pw is not None and baseline_q_pw is not None) else None
            delta_vs_base_n = (n_pw - baseline_n_pw) if (n_pw is not None and baseline_n_pw is not None) else None
            delta_vs_prev_q = (q_pw - prev_kept_q_pw) if (q_pw is not None and prev_kept_q_pw is not None) else None
            delta_vs_prev_n = (n_pw - prev_kept_n_pw) if (n_pw is not None and prev_kept_n_pw is not None) else None

            if delta_vs_prev_q is None:
                keep_tier = False
                keep_reason = "Pairwise accuracy unavailable."
            elif delta_vs_prev_q < min_pairwise_lift:
                keep_tier = False
                keep_reason = (
                    f"Query-CV pairwise delta {delta_vs_prev_q:+.4f} vs {best_kept_tier} "
                    f"is below clean-lift bar ({min_pairwise_lift:+.4f})."
                )
            elif niche_cv.get("available") and delta_vs_prev_n is not None and delta_vs_prev_n < -1e-9:
                keep_tier = False
                keep_reason = (
                    f"Query-CV pairwise lifted {delta_vs_prev_q:+.4f}, but niche-disjoint pairwise "
                    f"regressed by {delta_vs_prev_n:+.4f} vs {best_kept_tier}."
                )
            else:
                keep_tier = True
                niche_msg = (
                    f", niche-disjoint delta {delta_vs_prev_n:+.4f}"
                    if delta_vs_prev_n is not None
                    else ""
                )
                keep_reason = (
                    f"Query-CV pairwise lifted {delta_vs_prev_q:+.4f} vs {best_kept_tier}"
                    f"{niche_msg} without niche regression."
                )

        if keep_tier:
            best_kept_tier = tier_name
            kept_tiers.append(tier_name)
            prev_kept_q_pw = q_pw
            prev_kept_n_pw = n_pw

        tiers_report[tier_name] = {
            "features": list(feat_names),
            "added_features": list(added_by_tier[tier_name]),
            "n_features": len(feat_names),
            "feature_coverage": _feature_coverage(usable_rows, feat_names),
            "query_cv": query_cv,
            "niche_cv": niche_cv,
            "delta_vs_baseline": {
                "query_cv_pairwise": delta_vs_base_q,
                "niche_cv_pairwise": delta_vs_base_n,
            },
            "delta_vs_prev_kept": {
                "query_cv_pairwise": delta_vs_prev_q,
                "niche_cv_pairwise": delta_vs_prev_n,
            },
            "keep_tier": keep_tier,
            "keep_reason": keep_reason,
        }

    return {
        "measured": True,
        "label": "PREDICTED",
        "n_input": len(examples),
        "n_excluded_site": n_excluded,
        "n_invalid": n_invalid,
        "n_usable": len(usable_rows),
        "n_queries": len(usable_queries),
        "n_niches": len(niches),
        "niches": niches,
        "n_folds_requested": int(n_folds),
        "n_folds_used": tiers_report["tier0_baseline"]["query_cv"]["n_folds"],
        "min_pairwise_lift": float(min_pairwise_lift),
        "recency_half_life_days": RECENCY_HALF_LIFE_DAYS,
        "tiers": tiers_report,
        "recommended_tier": best_kept_tier,
        "kept_tiers": kept_tiers,
        "note": (
            f"PREDICTED cross-validated ranking agreement against observed positions "
            f"across {len(usable_queries)} queries and {len(niches)} niche(s). "
            f"Recommended tier: {best_kept_tier}."
        ),
    }


def _fmt(value: float | None, digits: int = 3) -> str:
    if value is None:
        return "n/a"
    return f"{value:.{digits}f}"


def render_ablation_markdown(report: Mapping[str, Any]) -> str:
    """Render a clean `docs/ABLATION_RESULTS.md` report."""
    lines: list[str] = [
        "# Category Web Feature Ablation Results",
        "",
        "Positions are REAL (or test-fixture) search rankings; all CV metrics are PREDICTED.",
        f"Excluded sites never enter training or evaluation: {', '.join(sorted(EXCLUDED_SITES))}.",
        f"Recency weighting: `0.5 ** (age_days / {report.get('recency_half_life_days', RECENCY_HALF_LIFE_DAYS):.0f}) * consensus_weight`.",
        "",
    ]

    if not report.get("measured"):
        lines.extend(
            [
                "## Status: NOT MEASURED",
                "",
                str(report.get("note") or "Insufficient usable queries."),
                "",
            ]
        )
        return "\n".join(lines)

    lines.extend(
        [
            "## Dataset Summary",
            "",
            f"- Usable examples: {report.get('n_usable', 0)} "
            f"(input: {report.get('n_input', 0)}, excluded site rows: {report.get('n_excluded_site', 0)})",
            f"- Queries: {report.get('n_queries', 0)} across {report.get('n_niches', 0)} niche(s) "
            f"({', '.join(report.get('niches') or [])})",
            f"- Query-grouped CV folds: {report.get('n_folds_used', 0)}",
            f"- Recommended tier: `{report.get('recommended_tier')}`",
            "",
            "## Query-Grouped K-Fold CV (PREDICTED)",
            "",
            "| Tier | Features | Pairwise | NDCG@10 | Spearman | Top-3 Hit | Delta vs Baseline | Keep | Reason |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |",
        ]
    )

    tiers = report.get("tiers") or {}
    for tier_name in TIER_ORDER:
        entry = tiers.get(tier_name)
        if not entry:
            continue
        qcv = entry.get("query_cv") or {}
        delta = (entry.get("delta_vs_baseline") or {}).get("query_cv_pairwise")
        delta_str = f"{delta:+.3f}" if delta is not None else "n/a"
        keep_str = "YES" if entry.get("keep_tier") else "NO"
        lines.append(
            f"| `{tier_name}` | {entry.get('n_features', 0)} | "
            f"{_fmt(qcv.get('pairwise_accuracy'))} | {_fmt(qcv.get('ndcg_at_10'))} | "
            f"{_fmt(qcv.get('spearman'))} | {_fmt(qcv.get('top3_hit_rate'))} | "
            f"{delta_str} | {keep_str} | {entry.get('keep_reason', '')} |"
        )
    lines.append("")

    lines.append("## Niche-Disjoint Leave-One-Niche-Out CV (PREDICTED)")
    lines.append("")
    has_niche = any((tiers.get(name) or {}).get("niche_cv", {}).get("available") for name in TIER_ORDER)
    if not has_niche:
        lines.append("Niche-disjoint CV not available (requires >= 2 niches).")
    else:
        lines.extend(
            [
                "| Tier | Pairwise | NDCG@10 | Spearman | Top-3 Hit | Delta vs Baseline | Pairs |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for tier_name in TIER_ORDER:
            entry = tiers.get(tier_name)
            if not entry:
                continue
            ncv = entry.get("niche_cv") or {}
            delta_n = (entry.get("delta_vs_baseline") or {}).get("niche_cv_pairwise")
            delta_str = f"{delta_n:+.3f}" if delta_n is not None else "n/a"
            lines.append(
                f"| `{tier_name}` | {_fmt(ncv.get('pairwise_accuracy'))} | "
                f"{_fmt(ncv.get('ndcg_at_10'))} | {_fmt(ncv.get('spearman'))} | "
                f"{_fmt(ncv.get('top3_hit_rate'))} | {delta_str} | {ncv.get('n_pairs', 0)} |"
            )
    lines.append("")

    if report.get("note"):
        lines.extend(["## Decision", "", str(report["note"]), ""])

    return "\n".join(lines)
