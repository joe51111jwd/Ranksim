"""Tests for counterfactual edit eval, temporal delta model, and Category Web ablations.

All datasets constructed here are SYNTHETIC test fixtures. Never interpret
these numbers as real Google accuracy.
"""

from __future__ import annotations

import json
import math
from datetime import date, timedelta

import numpy as np
import pytest

from aeo.ranksim.edit_eval import (
    MIN_CLEAN_EVENTS,
    NUMERIC_DIFF_FEATURES,
    EditDeltaModel,
    counterfactual_ranker_eval,
    extract_diff_feature_vector,
    filter_clean_edit_events,
    predict_edit_outcome,
    render_edit_findings_markdown,
    train_and_eval_edit_delta,
)
from aeo.ranksim.web_ablation import (
    FEATURE_TIERS,
    TIER_ORDER,
    compute_example_weight,
    render_ablation_markdown,
    run_ablation_suite,
)


def _synthetic_edit_event(
    event_id: int,
    *,
    domain: str = "example.com",
    url: str | None = None,
    t2_date: str = "2026-11-10",
    edit_detected_date: str | None = None,
    rank_before: float = 10.0,
    rank_delta: float | None = 3.0,
    domain_median_delta: float | None = 0.2,
    in_core_update_window: bool = False,
    is_control: bool = False,
    edit_category: str = "content_depth",
    diff_features: dict | None = None,
) -> dict:
    if url is None:
        url = f"https://{domain}/page-{event_id}"
    rank_after = (rank_before - rank_delta) if rank_delta is not None else None
    return {
        "id": event_id,
        "url": url,
        "domain": domain,
        "search": f"synthetic query {event_id % 5}",
        "niche": "construction_software",
        "source": "SYNTHETIC_FIXTURE",
        "t1_date": "2026-10-01",
        "edit_detected_date": edit_detected_date or t2_date,
        "t2_date": t2_date,
        "rank_before": rank_before,
        "rank_after": rank_after,
        "rank_delta": rank_delta,
        "domain_median_delta": domain_median_delta,
        "in_core_update_window": in_core_update_window,
        "is_control": is_control,
        "diff_features_json": json.dumps(diff_features or {}),
        "edit_category": edit_category,
        "summary": "SYNTHETIC test event",
    }


def test_numeric_diff_features_preserve_nan_never_zero():
    assert len(NUMERIC_DIFF_FEATURES) == 24
    assert NUMERIC_DIFF_FEATURES[0] == "pre_edit_rank"
    assert NUMERIC_DIFF_FEATURES[-1] == "llm_relevance_delta"

    vec = extract_diff_feature_vector(
        {
            "pct_text_changed": 0.35,
            "title_changed": True,
            "added_faq": False,
            "delta_bm25f": None,
            "delta_word_count": "nan",
        },
        pre_edit_rank=None,
    )
    idx = {name: i for i, name in enumerate(NUMERIC_DIFF_FEATURES)}
    assert vec[idx["pct_text_changed"]] == pytest.approx(0.35)
    assert vec[idx["title_changed"]] == 1.0
    assert vec[idx["added_faq"]] == 0.0
    # Missing, None, and "nan" must remain NaN, NEVER 0.0.
    assert np.isnan(vec[idx["pre_edit_rank"]])
    assert np.isnan(vec[idx["delta_bm25f"]])
    assert np.isnan(vec[idx["delta_word_count"]])
    assert np.isnan(vec[idx["delta_cat_internal_pagerank"]])
    assert np.isnan(vec[idx["llm_relevance_delta"]])


def test_filter_clean_edit_events_excludes_smartcrew_core_updates_and_domain_shocks():
    events = [
        # Excluded client site in all spellings
        _synthetic_edit_event(1, domain="smartcrewhq.com", rank_delta=5.0),
        _synthetic_edit_event(2, domain="www.SmartCrewHQ.com", rank_delta=4.0),
        _synthetic_edit_event(3, domain="other.com", url="https://blog.smartcrewhq.com/x", rank_delta=4.0),
        # Core update window
        _synthetic_edit_event(4, domain="clean1.com", in_core_update_window=True, rank_delta=4.0),
        # Domain-wide shift >= 3.0 (positive and negative)
        _synthetic_edit_event(5, domain="clean2.com", domain_median_delta=3.0, rank_delta=4.0),
        _synthetic_edit_event(6, domain="clean3.com", domain_median_delta=-4.2, rank_delta=-5.0),
        # Missing / non-finite rank_delta
        _synthetic_edit_event(7, domain="clean4.com", rank_delta=None),
        _synthetic_edit_event(8, domain="clean5.com", rank_delta=float("nan")),
        # Valid clean events (including None domain shift and control=True)
        _synthetic_edit_event(9, domain="clean6.com", domain_median_delta=None, rank_delta=3.5),
        _synthetic_edit_event(10, domain="clean7.com", domain_median_delta=-2.9, rank_delta=0.0, is_control=True),
    ]
    clean = filter_clean_edit_events(events)
    assert [ev["id"] for ev in clean] == [9, 10]

    stricter = filter_clean_edit_events(events, max_domain_shift=2.0)
    assert [ev["id"] for ev in stricter] == [9]


def test_counterfactual_ranker_eval_directional_auc_ties_and_exclusion():
    events = [
        # Climbers (>= 3.0)
        _synthetic_edit_event(1, domain="a.com", rank_delta=5.0),
        _synthetic_edit_event(2, domain="b.com", rank_delta=3.0),
        _synthetic_edit_event(3, domain="c.com", rank_delta=4.0),  # score tie -> counted separately, not correct
        # Droppers (<= -3.0)
        _synthetic_edit_event(4, domain="d.com", rank_delta=-4.0),
        _synthetic_edit_event(5, domain="e.com", rank_delta=-3.5),  # wrong sign
        # Controls (flat or is_control=True)
        _synthetic_edit_event(6, domain="f.com", rank_delta=0.5),
        _synthetic_edit_event(7, domain="g.com", rank_delta=0.0, is_control=True),
        _synthetic_edit_event(8, domain="h.com", rank_delta=-0.8, is_control=True),
        # Moderate move (answered, neither mover nor control)
        _synthetic_edit_event(9, domain="i.com", rank_delta=2.0),
        # Excluded site must be ignored even if answered
        _synthetic_edit_event(10, domain="www.smartcrewhq.com", rank_delta=8.0),
        # Unanswered event
        _synthetic_edit_event(11, domain="j.com", rank_delta=6.0),
    ]
    score_deltas = {
        1: 0.90,
        2: 0.60,
        3: 0.00,  # tie on mover
        4: -0.70,
        5: 0.25,  # wrong direction on dropper
        6: 0.10,
        7: -0.20,
        8: 0.05,
        9: 0.30,
        10: 5.00,  # smartcrewhq.com must be excluded
    }

    res = counterfactual_ranker_eval(events, score_deltas, move_threshold=3.0)
    assert res["label"] == "PREDICTED"
    assert res["n_excluded_site"] == 1
    assert res["n_answered"] == 9
    assert res["n_movers"] == 5
    assert res["n_climbers"] == 3
    assert res["n_droppers"] == 2
    assert res["n_controls"] == 3
    assert res["n_correct"] == 3  # ids 1, 2, 4
    assert res["n_wrong"] == 1    # id 5
    assert res["n_ties"] == 1     # id 3
    assert res["directional_accuracy"] == pytest.approx(3 / 5)
    assert res["directional_accuracy_decided_only"] == pytest.approx(3 / 4)
    assert res["tie_rate"] == pytest.approx(1 / 5)
    # Climber scores [0.90, 0.60, 0.00] vs control scores [0.10, -0.20, 0.05]:
    # 0.90 > all 3 (3), 0.60 > all 3 (3), 0.00 > -0.20 only (1) => 7 / 9
    assert res["climber_vs_control_auc"] == pytest.approx(7.0 / 9.0)


def test_train_and_eval_edit_delta_refuses_insufficient_data():
    # 15 raw events, but only 10 survive clean filtering (< 12 required).
    events = [
        _synthetic_edit_event(i, domain=f"site{i}.com", t2_date=f"2026-10-{i:02d}", rank_delta=3.0)
        for i in range(1, 11)
    ] + [
        _synthetic_edit_event(11, domain="smartcrewhq.com", t2_date="2026-10-11", rank_delta=4.0),
        _synthetic_edit_event(12, domain="bad1.com", in_core_update_window=True, rank_delta=4.0),
        _synthetic_edit_event(13, domain="bad2.com", domain_median_delta=3.2, rank_delta=4.0),
        _synthetic_edit_event(14, domain="bad3.com", rank_delta=None),
        _synthetic_edit_event(15, domain="bad4.com", rank_delta=float("nan")),
    ]
    assert MIN_CLEAN_EVENTS == 12
    report = train_and_eval_edit_delta(events)
    assert report["measured"] is False
    assert report["n_clean"] == 10
    assert report["metrics"] == {}
    assert report["model_bundle"] is None
    assert "NOT MEASURED" in report["note"]
    assert len(report["category_breakdown"]) == 1
    assert report["category_breakdown"][0]["label"] == "REAL"

    md = render_edit_findings_markdown(report)
    assert "NOT MEASURED" in md
    assert "REAL" in md
    assert "\u2014" not in md and "\u2013" not in md


def _make_synthetic_edit_corpus(n: int = 48) -> list[dict]:
    """Deterministic SYNTHETIC edit events with strong signal in diff features."""
    rng = np.random.default_rng(20261205)
    start = date(2026, 9, 1)
    categories = ("content_depth", "title_h1_rewrite", "faq_schema", "internal_linking")
    events: list[dict] = []
    for i in range(n):
        # Assign multiple events per day to exercise boundary date tie handling too.
        day = (start + timedelta(days=i // 2)).isoformat()
        # First 36 events use domains d0..d5; newest 12 include unseen domains u0..u2.
        if i < int(n * 0.75):
            domain = f"traindom{i % 6}.com"
        else:
            domain = f"unseendom{i % 3}.com" if i % 2 == 0 else f"traindom{i % 6}.com"

        delta_bm25f = float(rng.normal(0.0, 1.5))
        delta_emb = float(rng.normal(0.0, 0.3))
        added_faq = i % 3 == 0
        delta_cat_pr = float(rng.normal(0.0, 0.5))
        noise = float(rng.normal(0.0, 0.4))
        rank_delta = 2.4 * delta_bm25f + 5.0 * delta_emb + (1.5 if added_faq else -0.5) + noise

        diff = {
            "pct_text_changed": float(np.clip(abs(delta_bm25f) * 0.2 + 0.05, 0.01, 0.95)),
            "delta_word_count": int(round(delta_bm25f * 180)),
            "word_count_ratio": float(np.clip(1.0 + delta_bm25f * 0.15, 0.4, 3.0)),
            "title_changed": delta_bm25f > 0.2,
            "delta_bm25_title": delta_bm25f * 0.8,
            "h1_changed": delta_emb > 0.0,
            "delta_bm25f": delta_bm25f,
            "added_faq": added_faq,
            "delta_embedding_query_cosine": delta_emb,
            "delta_cat_internal_pagerank": delta_cat_pr,
            # Intentionally omit some features so NaN handling is tested in real training!
        }
        events.append(
            _synthetic_edit_event(
                i + 1,
                domain=domain,
                t2_date=day,
                rank_before=12.0,
                rank_delta=round(rank_delta, 3),
                domain_median_delta=0.1,
                edit_category=categories[i % len(categories)],
                diff_features=diff,
            )
        )
    # Shuffle input order to verify temporal sorting works regardless of input order.
    perm = rng.permutation(len(events))
    shuffled = [events[idx] for idx in perm]
    # Inject smartcrewhq.com row at newest date to prove it never leaks into test or train.
    shuffled.append(
        _synthetic_edit_event(
            9999,
            domain="smartcrewhq.com",
            t2_date="2026-12-31",
            rank_delta=9.0,
            diff_features={"delta_bm25f": 5.0},
        )
    )
    return shuffled


def test_train_and_eval_edit_delta_temporal_split_and_prediction():
    events = _make_synthetic_edit_corpus(48)
    report = train_and_eval_edit_delta(events, improve_threshold=2.0, test_fraction=0.25)

    assert report["measured"] is True
    assert report["label"] == "PREDICTED"
    assert report["n_input"] == 49
    assert report["n_clean"] == 48  # smartcrewhq.com excluded

    split = report["split"]
    # Strictly disjoint temporal cutoff (no future leakage).
    assert split["strict_disjoint_dates"] is True
    assert split["train_max_date"] is not None and split["test_min_date"] is not None
    assert split["train_max_date"] < split["test_min_date"]
    assert split["train_max_date"] <= split["test_min_date"]
    assert split["n_train"] + split["n_test"] == 48

    metrics = report["metrics"]
    assert metrics["roc_auc"] is not None and metrics["roc_auc"] > 0.75
    assert metrics["precision_at_top_quartile"] is not None and metrics["precision_at_top_quartile"] >= 0.5
    assert metrics["mae"] < metrics["baseline_mae"]
    assert metrics["directional_accuracy"] is not None and metrics["directional_accuracy"] > 0.7

    domain_slice = report["domain_slice"]
    assert domain_slice["n_unseen_domain_events"] > 0
    assert domain_slice["unseen_domain_metrics"]["n"] == domain_slice["n_unseen_domain_events"]
    assert len(domain_slice["per_domain"]) == domain_slice["n_test_domains"]

    categories = report["category_breakdown"]
    assert len(categories) == 4
    assert sum(row["count"] for row in categories) == 48
    for row in categories:
        assert row["label"] == "REAL"
        assert 0.0 <= row["win_rate"] <= 1.0

    importances = report["feature_importances"]
    assert len(importances) == len(NUMERIC_DIFF_FEATURES)
    top_names = {row["feature"] for row in importances[:5]}
    assert "delta_bm25f" in top_names or "delta_embedding_query_cosine" in top_names

    # Test JSON round-trip of model_bundle and predict_edit_outcome.
    bundle = json.loads(json.dumps(report["model_bundle"]))
    good_edit = predict_edit_outcome(
        bundle,
        {
            "delta_bm25f": 3.0,
            "delta_embedding_query_cosine": 0.6,
            "added_faq": True,
        },
        pre_edit_rank=12.0,
    )
    weak_edit = predict_edit_outcome(
        bundle,
        {
            "delta_bm25f": -2.5,
            "delta_embedding_query_cosine": -0.5,
            "added_faq": False,
        },
        pre_edit_rank=12.0,
    )
    assert good_edit["label"] == "PREDICTED"
    assert weak_edit["label"] == "PREDICTED"
    assert 0.0 <= weak_edit["predicted_improve_prob"] <= 1.0
    assert 0.0 <= good_edit["predicted_improve_prob"] <= 1.0
    assert good_edit["predicted_improve_prob"] > weak_edit["predicted_improve_prob"]
    assert good_edit["predicted_rank_delta"] > weak_edit["predicted_rank_delta"]

    # Also accepts EditDeltaModel instance directly.
    model_obj = EditDeltaModel.from_bundle(bundle)
    direct = predict_edit_outcome(model_obj, {"delta_bm25f": 3.0})
    assert direct["label"] == "PREDICTED"

    # Markdown report checks.
    combined = dict(report)
    combined["benchmark_a"] = counterfactual_ranker_eval(
        events,
        {ev["id"]: ev["rank_delta"] for ev in events if ev["id"] != 9999},
    )
    md = render_edit_findings_markdown(combined)
    assert "# Edit Outcome Findings" in md
    assert "REAL" in md and "PREDICTED" in md
    assert "Held-Out Domain Evaluation Slice" in md
    assert "Empirical Edit Outcomes by Category" in md
    assert "\u2014" not in md and "\u2013" not in md


def test_train_and_eval_edit_delta_handles_single_class_training():
    # All training edits are non-improving (< 2.0), test has mixed outcomes.
    events = [
        _synthetic_edit_event(
            i + 1,
            domain=f"d{i % 3}.com",
            t2_date=(date(2026, 9, 1) + timedelta(days=i)).isoformat(),
            rank_delta=0.5 if i < 12 else (3.5 if i % 2 == 0 else -1.0),
            diff_features={"delta_bm25f": float(i - 10)},
        )
        for i in range(16)
    ]
    report = train_and_eval_edit_delta(events, improve_threshold=2.0, test_fraction=0.25)
    assert report["measured"] is True
    assert report["model_bundle"]["classifier_model_str"] is None
    assert report["model_bundle"]["constant_improve_prob"] == 0.0
    pred = predict_edit_outcome(report["model_bundle"], {"delta_bm25f": 1.0})
    assert pred["predicted_improve_prob"] == 0.0
    assert pred["label"] == "PREDICTED"


def test_recency_weight_formula():
    assert compute_example_weight({}) == pytest.approx(1.0)
    assert compute_example_weight({"age_days": 0.0, "consensus_weight": 1.0}) == pytest.approx(1.0)
    assert compute_example_weight({"age_days": 75.0}) == pytest.approx(0.5)
    assert compute_example_weight({"age_days": 150.0, "consensus_weight": 0.4}) == pytest.approx(0.25 * 0.4)


def _make_synthetic_ablation_dataset(*, tier3_overfits_niches: bool = True) -> list[dict]:
    """Build multi-niche SYNTHETIC SERP dataset where tier0 < tier1 < tier2."""
    rng = np.random.default_rng(9876)
    niches = ["heavy_civil", "commercial_hvac", "dental_practice"]
    examples: list[dict] = []
    for n_idx, niche in enumerate(niches):
        for q_idx in range(5):
            query = f"{niche} query {q_idx}"
            n_docs = 8
            bm25f = rng.normal(0.0, 1.0, n_docs)
            bm25_title = bm25f * 0.6 + rng.normal(0.0, 0.3, n_docs)
            emb = rng.normal(0.0, 1.0, n_docs)
            cat_pr = rng.normal(0.0, 1.0, n_docs)
            cluster_cov = rng.normal(0.0, 1.0, n_docs)
            dfs_rank = rng.normal(0.0, 1.0, n_docs)
            noise = rng.normal(0.0, 0.15, n_docs)

            if tier3_overfits_niches:
                # Tier 0 weak, Tier 1 adds emb, Tier 2 adds strong universal Category Web signal,
                # Tier 3 has niche-flipped signal so niche-disjoint CV regresses!
                niche_sign = 1.0 if n_idx < 2 else -2.5
                latent = 0.4 * bm25f + 1.0 * emb + 1.6 * cat_pr + 1.1 * cluster_cov + 0.6 * niche_sign * dfs_rank + noise
                dfs_feat = dfs_rank
            else:
                latent = 0.4 * bm25f + 0.9 * emb + 1.3 * cat_pr + 1.4 * dfs_rank + noise
                dfs_feat = dfs_rank

            order = np.argsort(-latent)
            positions = np.empty(n_docs, dtype=float)
            for rank, idx in enumerate(order, start=1):
                positions[idx] = float(rank)

            for idx in range(n_docs):
                dom = f"site-{n_idx}-{idx}.com"
                examples.append(
                    {
                        "query": query,
                        "niche": niche,
                        "url": f"https://{dom}/p/{q_idx}",
                        "domain": dom,
                        "position": positions[idx],
                        "age_days": float((q_idx * 15) % 90),
                        "consensus_weight": 1.0,
                        "features": {
                            "bm25f": float(bm25f[idx]),
                            "bm25_title": float(bm25_title[idx]),
                            "bm25_h1": float(bm25_title[idx] * 0.5),
                            "bm25_headings": float(bm25f[idx] * 0.4),
                            "bm25_body": float(bm25f[idx] * 0.8),
                            "word_count": float(800 + idx * 50),
                            "table_count": float(idx % 3),
                            "has_faq": idx % 2 == 0,
                            "freshness": 0.7,
                            "topic_coverage": float(0.4 + 0.05 * bm25f[idx]),
                            "embedding_cosine": float(emb[idx]),
                            "cat_internal_pagerank": float(cat_pr[idx]),
                            "cat_cross_domain_inlinks": float(cat_pr[idx] * 0.5),
                            "cat_anchor_bm25": float(cat_pr[idx] * 0.3),
                            "site_focus": float(0.6 + 0.1 * cluster_cov[idx]),
                            "site_radius": float(0.4 - 0.1 * cluster_cov[idx]),
                            "category_cluster_coverage": float(cluster_cov[idx]),
                            "link_depth": float(1 + (idx % 3)),
                            "orphan": False,
                            "cannibalization_score": 0.1,
                            "domain_archetype_code": float(idx % 4),
                            "cc_log_pagerank": float(3.0 + 0.1 * idx),
                            "cc_log_hc": float(2.0 + 0.1 * idx),
                            "dfs_backlink_rank": float(dfs_feat[idx]),
                            "llm_relevance": float(dfs_feat[idx] * 0.8) if not tier3_overfits_niches else float(rng.normal()),
                        },
                    }
                )
    # Inject smartcrewhq.com examples that must be excluded completely.
    examples.append(
        {
            "query": "heavy_civil query 0",
            "niche": "heavy_civil",
            "url": "https://www.smartcrewhq.com/dirt-work",
            "domain": "smartcrewhq.com",
            "position": 1.0,
            "features": {"bm25f": 99.0},
        }
    )
    return examples


def test_run_ablation_suite_multi_niche_and_keep_tier_gate():
    assert list(FEATURE_TIERS) == list(TIER_ORDER)
    examples = _make_synthetic_ablation_dataset(tier3_overfits_niches=True)
    report = run_ablation_suite(examples, n_folds=5)

    assert report["measured"] is True
    assert report["label"] == "PREDICTED"
    assert report["n_excluded_site"] == 1
    assert report["n_queries"] == 15
    assert report["n_niches"] == 3

    tiers = report["tiers"]
    t0 = tiers["tier0_baseline"]
    t1 = tiers["tier1_embeddings"]
    t2 = tiers["tier2_category_web"]
    t3 = tiers["tier3_authority_llm"]

    assert t0["keep_tier"] is True
    assert t1["query_cv"]["pairwise_accuracy"] > t0["query_cv"]["pairwise_accuracy"]
    assert t2["query_cv"]["pairwise_accuracy"] > t1["query_cv"]["pairwise_accuracy"]
    assert t2["keep_tier"] is True

    # Niche-disjoint CV must run across all 3 niches and detect tier3 niche regression or non-improvement.
    assert t2["niche_cv"]["available"] is True
    assert t2["niche_cv"]["n_niches"] == 3
    assert len(t2["niche_cv"]["per_niche"]) == 3
    assert t2["niche_cv"]["pairwise_accuracy"] > t0["niche_cv"]["pairwise_accuracy"]
    assert t3["keep_tier"] is False
    assert report["recommended_tier"] == "tier2_category_web"

    md = render_ablation_markdown(report)
    assert "# Category Web Feature Ablation Results" in md
    assert "Query-Grouped K-Fold CV" in md
    assert "Niche-Disjoint Leave-One-Niche-Out CV" in md
    assert "tier2_category_web" in md
    assert "\u2014" not in md and "\u2013" not in md


def test_run_ablation_suite_keeps_tier3_when_universal_signal_lifts_both():
    examples = _make_synthetic_ablation_dataset(tier3_overfits_niches=False)
    report = run_ablation_suite(examples, n_folds=5)
    assert report["measured"] is True
    tiers = report["tiers"]
    assert tiers["tier2_category_web"]["keep_tier"] is True
    assert tiers["tier3_authority_llm"]["keep_tier"] is True
    assert tiers["tier3_authority_llm"]["niche_cv"]["pairwise_accuracy"] >= tiers["tier2_category_web"]["niche_cv"]["pairwise_accuracy"]
    assert report["recommended_tier"] == "tier3_authority_llm"


def test_run_ablation_suite_recency_weighting_prioritizes_fresh_snapshots():
    from aeo.ranksim.web_ablation import _fit_and_predict_lambdarank, _prepare_rows, _score_groups

    # Train on 6 queries that each have:
    # - Fresh snapshot (age_days=0, consensus_weight=1.0): ranking increases with cat_internal_pagerank
    # - Stale corrupted snapshot (age_days=600, consensus_weight=0.05): inverted ranking
    # Fresh snapshot has >5000x weight of the stale snapshot, so a held-out fresh query
    # must be ranked near-perfectly (whereas equal weights would fail near 0.5).
    rng = np.random.default_rng(77)
    examples: list[dict] = []
    for q_idx in range(7):
        query = f"freshness test query {q_idx}"
        scores = rng.normal(0.0, 1.0, 8)
        order_fresh = np.argsort(-scores)
        pos_fresh = {idx: rank for rank, idx in enumerate(order_fresh, start=1)}
        order_stale = np.argsort(scores)  # inverted!
        pos_stale = {idx: rank for rank, idx in enumerate(order_stale, start=1)}
        for idx in range(8):
            url = f"https://dom{idx}.com/q{q_idx}"
            feats = {"bm25f": 0.1 * idx, "embedding_cosine": 0.1, "cat_internal_pagerank": float(scores[idx])}
            examples.append(
                {
                    "query": query,
                    "niche": "single_niche",
                    "url": url,
                    "domain": f"dom{idx}.com",
                    "position": float(pos_fresh[idx]),
                    "age_days": 0.0,
                    "consensus_weight": 1.0,
                    "snapshot_date": "2026-11-30",
                    "features": feats,
                }
            )
            if q_idx < 6:
                examples.append(
                    {
                        "query": query,
                        "niche": "single_niche",
                        "url": url,
                        "domain": f"dom{idx}.com",
                        "position": float(pos_stale[idx]),
                        "age_days": 600.0,
                        "consensus_weight": 0.05,
                        "snapshot_date": "2025-04-01",
                        "features": feats,
                    }
                )

    rows, _, _ = _prepare_rows(examples)
    train_rows = [r for r in rows if r["query"] != "freshness test query 6"]
    val_rows = [r for r in rows if r["query"] == "freshness test query 6"]
    feats = FEATURE_TIERS["tier2_category_web"]

    weighted_preds = _fit_and_predict_lambdarank(train_rows, val_rows, feats)
    weighted_score = _score_groups([(val_rows, weighted_preds)])

    unweighted_train = [{**r, "weight": 1.0} for r in train_rows]
    unweighted_preds = _fit_and_predict_lambdarank(unweighted_train, val_rows, feats)
    unweighted_score = _score_groups([(val_rows, unweighted_preds)])

    assert weighted_score["pairwise_accuracy"] > 0.85
    assert weighted_score["pairwise_accuracy"] > unweighted_score["pairwise_accuracy"]

    # Also verify single-niche run_ablation_suite executes cleanly (niche_cv unavailable).
    single_niche_examples = [ex for ex in examples if ex["snapshot_date"] == "2026-11-30"]
    report = run_ablation_suite(single_niche_examples, n_folds=3)
    assert report["measured"] is True
    t2 = report["tiers"]["tier2_category_web"]
    assert t2["niche_cv"]["available"] is False
    assert t2["query_cv"]["pairwise_accuracy"] > 0.75


def test_run_ablation_suite_refuses_insufficient_queries():
    examples = [
        {"query": "only one query", "niche": "n1", "url": "https://a.com/1", "domain": "a.com", "position": 1, "features": {"bm25f": 1.0}},
        {"query": "only one query", "niche": "n1", "url": "https://b.com/2", "domain": "b.com", "position": 2, "features": {"bm25f": 0.5}},
    ]
    report = run_ablation_suite(examples)
    assert report["measured"] is False
    assert report["recommended_tier"] is None
    assert "NOT MEASURED" in render_ablation_markdown(report)


def test_llm_relevance_delta_fallback_and_web_ablation_nan_preservation():
    vec = extract_diff_feature_vector({"before_relevance": 0.25, "after_relevance": 0.80})
    idx = {name: i for i, name in enumerate(NUMERIC_DIFF_FEATURES)}
    assert vec[idx["llm_relevance_delta"]] == pytest.approx(0.55)

    vec_partial = extract_diff_feature_vector({"after_relevance": 0.80})
    assert np.isnan(vec_partial[idx["llm_relevance_delta"]])

    from aeo.ranksim.web_ablation import _extract_feature_matrix

    mat = _extract_feature_matrix(
        [
            {"features": {"bm25f": 1.2, "domain_archetype": "directory"}},
            {"features": {"bm25f": None}},
        ],
        FEATURE_TIERS["tier2_category_web"],
    )
    t2_idx = {name: i for i, name in enumerate(FEATURE_TIERS["tier2_category_web"])}
    assert mat[0, t2_idx["bm25f"]] == pytest.approx(1.2)
    assert mat[0, t2_idx["domain_archetype_code"]] == pytest.approx(3.0)
    assert np.isnan(mat[0, t2_idx["cat_internal_pagerank"]])
    assert np.isnan(mat[1, t2_idx["bm25f"]])
    assert np.isnan(mat[1, t2_idx["domain_archetype_code"]])


def test_web_store_round_trip_edit_eval_integration(tmp_path):
    from aeo.ranksim.edit_eval import load_edit_events_from_store
    from aeo.ranksim.web_store import WebStore

    db_path = tmp_path / "web_store.db"
    store = WebStore(db_path)
    events = _make_synthetic_edit_corpus(20)
    for ev in events:
        if "smartcrewhq.com" in ev["domain"]:
            continue
        store.insert_edit_event(ev)

    loaded = load_edit_events_from_store(db_path, niche="construction_software", clean_only=True)
    assert len(loaded) == 20
    report = train_and_eval_edit_delta(loaded)
    assert report["measured"] is True
    assert report["split"]["train_max_date"] < report["split"]["test_min_date"]


