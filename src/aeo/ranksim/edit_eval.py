"""Clean counterfactual evaluation and temporal delta modeling for real page edits.

Benchmark A scores an existing ranker's counterfactual score deltas
(`after_score - before_score`) against observed rank movements and matched
flat controls. Benchmark B trains regularized LightGBM classifiers and Huber
regressors on a strict temporal split (no future leakage) to predict whether
an edit improves ranking and by how many positions.

Observed Google rank changes and empirical category tables are REAL. Model
outputs, probabilities, predicted deltas, and CV/holdout predictions are
PREDICTED. Sites in `EXCLUDED_SITES` (e.g. `smartcrewhq.com`) are strictly
excluded from all training and evaluation.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit

import numpy as np

from aeo.ranksim.forecast.config import EXCLUDED_SITES
from aeo.ranksim.site_history import site_key

NUMERIC_DIFF_FEATURES: tuple[str, ...] = (
    "pre_edit_rank",
    "pct_text_changed",
    "delta_word_count",
    "word_count_ratio",
    "title_changed",
    "delta_bm25_title",
    "h1_changed",
    "delta_bm25_h1",
    "delta_h2_count",
    "delta_bm25_headings",
    "delta_bm25_body",
    "delta_bm25f",
    "delta_table_count",
    "added_faq",
    "added_schema_count",
    "delta_internal_links",
    "delta_external_links",
    "updated_date_refreshed",
    "delta_query_token_coverage",
    "delta_embedding_query_cosine",
    "delta_cat_internal_pagerank",
    "intent_alignment_delta",
    "specificity_depth_delta",
    "llm_relevance_delta",
)

MIN_CLEAN_EVENTS = 12
DEFAULT_SEED = 42
_TIE_EPS = 1e-12

_LGB_BASE_PARAMS: dict[str, Any] = {
    "max_depth": 3,
    "num_leaves": 7,
    "min_child_samples": 5,
    "learning_rate": 0.05,
    "lambda_l2": 2.0,
    "subsample": 0.9,
    "colsample_bytree": 0.9,
    "verbosity": -1,
    "num_threads": 1,
    "deterministic": True,
    "force_col_wise": True,
    "seed": DEFAULT_SEED,
    "feature_fraction_seed": DEFAULT_SEED,
    "bagging_seed": DEFAULT_SEED,
}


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


def is_excluded_domain_or_url(value: Any) -> bool:
    """True if a domain, host, or URL belongs to `EXCLUDED_SITES`."""
    host = _extract_host(value)
    if not host:
        return False
    if host in EXCLUDED_SITES:
        return True
    key = site_key(host)
    if key in EXCLUDED_SITES:
        return True
    return any(host == excl or host.endswith("." + excl) for excl in EXCLUDED_SITES)


def is_excluded_event(event: Mapping[str, Any]) -> bool:
    """True if any domain, url, or site identifier on `event` belongs to `EXCLUDED_SITES`."""
    for field_name in ("domain", "url", "site"):
        val = event.get(field_name)
        if val and is_excluded_domain_or_url(val):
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


def _parse_diff_features(raw: Any) -> dict[str, Any]:
    if raw is None or raw == "":
        return {}
    if isinstance(raw, Mapping):
        return dict(raw)
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return dict(parsed) if isinstance(parsed, Mapping) else {}
        except (ValueError, TypeError):
            return {}
    return {}


def extract_diff_feature_vector(
    diff_features: Mapping[str, Any] | str | None,
    *,
    pre_edit_rank: float | None = None,
    feature_names: Sequence[str] = NUMERIC_DIFF_FEATURES,
) -> np.ndarray:
    """Extract ordered numeric feature vector; missing values remain `np.nan`."""
    parsed = _parse_diff_features(diff_features)
    row = np.full(len(feature_names), np.nan, dtype=np.float64)
    for idx, name in enumerate(feature_names):
        if name == "pre_edit_rank" and pre_edit_rank is not None:
            row[idx] = _to_float_or_nan(pre_edit_rank)
        elif name in parsed:
            row[idx] = _to_float_or_nan(parsed[name])
        elif name == "llm_relevance_delta":
            after_rel = _to_finite_float(parsed.get("after_relevance"))
            before_rel = _to_finite_float(parsed.get("before_relevance"))
            if after_rel is not None and before_rel is not None:
                row[idx] = float(after_rel - before_rel)
    return row


def extract_event_features(
    event: Mapping[str, Any],
    *,
    feature_names: Sequence[str] = NUMERIC_DIFF_FEATURES,
) -> np.ndarray:
    """Extract numeric feature vector from an edit event record without fabricating zeros."""
    raw_diff = event.get("diff_features_json")
    if raw_diff is None:
        raw_diff = event.get("diff_features")
    parsed = _parse_diff_features(raw_diff)
    pre_rank = parsed.get("pre_edit_rank")
    if _to_finite_float(pre_rank) is None:
        pre_rank = event.get("rank_before")
    pre_rank_float = _to_finite_float(pre_rank)
    return extract_diff_feature_vector(parsed, pre_edit_rank=pre_rank_float, feature_names=feature_names)


def load_edit_events_from_store(
    db_path: str | Path,
    *,
    niche: str | None = None,
    clean_only: bool = False,
) -> list[dict[str, Any]]:
    """Load edit events from `aeo.ranksim.web_store.WebStore` when available."""
    from aeo.ranksim.web_store import WebStore

    store = WebStore(db_path)
    try:
        return list(store.list_edit_events(niche=niche, clean_only=clean_only))
    finally:
        store.close()


def filter_clean_edit_events(
    events: Sequence[Mapping[str, Any]],
    *,
    max_domain_shift: float = 3.0,
) -> list[dict[str, Any]]:
    """Keep clean edit events, hard-excluding `EXCLUDED_SITES`, core update windows,
    large domain-wide shocks, and events lacking a finite `rank_delta`.
    """
    clean: list[dict[str, Any]] = []
    for event in events:
        if is_excluded_event(event):
            continue
        if bool(event.get("in_core_update_window")):
            continue
        domain_shift = _to_finite_float(event.get("domain_median_delta"))
        if domain_shift is not None and abs(domain_shift) >= max_domain_shift:
            continue
        rank_delta = _to_finite_float(event.get("rank_delta"))
        if rank_delta is None:
            continue
        clean.append(dict(event))
    return clean


def _roc_auc(scores: Sequence[float], labels: Sequence[bool]) -> float | None:
    """Exact ROC-AUC with half-credit for score ties; None if either class is empty."""
    s = np.asarray(scores, dtype=np.float64)
    y = np.asarray(labels, dtype=bool)
    keep = np.isfinite(s)
    s = s[keep]
    y = y[keep]
    n_pos = int(np.sum(y))
    n_neg = int(np.sum(~y))
    if n_pos == 0 or n_neg == 0:
        return None
    uniq, inv = np.unique(s, return_inverse=True)
    pos = np.bincount(inv, weights=y.astype(np.float64), minlength=len(uniq))
    neg = np.bincount(inv, weights=(~y).astype(np.float64), minlength=len(uniq))
    below = np.cumsum(neg) - neg
    return float(np.sum(pos * (below + 0.5 * neg)) / (n_pos * n_neg))


def _sign(value: float, *, eps: float = _TIE_EPS) -> int:
    if value > eps:
        return 1
    if value < -eps:
        return -1
    return 0


def counterfactual_ranker_eval(
    events: Sequence[Mapping[str, Any]],
    score_deltas: Mapping[int, float],
    *,
    move_threshold: float = 3.0,
) -> dict[str, Any]:
    """Benchmark A: evaluate ranker counterfactual score deltas (`after - before`)
    against observed edit rank movements and matched flat controls.

    Positive `rank_delta` means ranking improved (climbed to a better position).
    """
    n_excluded = 0
    n_missing_rank_delta = 0
    n_unanswered = 0
    answered: list[tuple[dict[str, Any], float, float]] = []

    for event in events:
        if is_excluded_event(event):
            n_excluded += 1
            continue
        rank_delta = _to_finite_float(event.get("rank_delta"))
        if rank_delta is None:
            n_missing_rank_delta += 1
            continue
        event_id = event.get("id")
        raw_pred = None
        if event_id in score_deltas:
            raw_pred = score_deltas[event_id]
        elif event_id is not None and str(event_id) in score_deltas:
            raw_pred = score_deltas[str(event_id)]  # type: ignore[index]
        pred_delta = _to_finite_float(raw_pred)
        if pred_delta is None:
            n_unanswered += 1
            continue
        answered.append((dict(event), rank_delta, pred_delta))

    movers: list[tuple[float, float]] = []
    climbers: list[float] = []
    controls: list[float] = []
    n_droppers = 0

    for event, rank_delta, pred_delta in answered:
        is_ctrl = bool(event.get("is_control"))
        is_climber = (not is_ctrl) and (rank_delta >= move_threshold)
        is_mover = (not is_ctrl) and (abs(rank_delta) >= move_threshold)
        if is_mover:
            movers.append((rank_delta, pred_delta))
            if rank_delta <= -move_threshold:
                n_droppers += 1
        if is_climber:
            climbers.append(pred_delta)
        elif is_ctrl or abs(rank_delta) <= 1.0:
            controls.append(pred_delta)

    n_correct = 0
    n_wrong = 0
    n_ties = 0
    for rank_delta, pred_delta in movers:
        p_sign = _sign(pred_delta)
        r_sign = _sign(rank_delta)
        if p_sign == 0:
            n_ties += 1
        elif p_sign == r_sign:
            n_correct += 1
        else:
            n_wrong += 1

    n_movers = len(movers)
    decided = n_correct + n_wrong
    directional_accuracy = (n_correct / n_movers) if n_movers > 0 else None
    directional_accuracy_decided = (n_correct / decided) if decided > 0 else None
    tie_rate = (n_ties / n_movers) if n_movers > 0 else None

    auc_scores = climbers + controls
    auc_labels = [True] * len(climbers) + [False] * len(controls)
    climber_vs_control_auc = _roc_auc(auc_scores, auc_labels)

    return {
        "label": "PREDICTED",
        "move_threshold": float(move_threshold),
        "n_events": len(events),
        "n_excluded_site": n_excluded,
        "n_missing_rank_delta": n_missing_rank_delta,
        "n_unanswered": n_unanswered,
        "n_answered": len(answered),
        "n_movers": n_movers,
        "n_climbers": len(climbers),
        "n_droppers": n_droppers,
        "n_controls": len(controls),
        "n_correct": n_correct,
        "n_wrong": n_wrong,
        "n_ties": n_ties,
        "tie_rate": tie_rate,
        "directional_accuracy": directional_accuracy,
        "directional_accuracy_decided_only": directional_accuracy_decided,
        "climber_vs_control_auc": climber_vs_control_auc,
    }


def _event_sort_date(event: Mapping[str, Any]) -> str:
    for key in ("t2_date", "edit_detected_date", "t1_date"):
        val = event.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()[:10]
    return ""


def _temporal_split(
    events: Sequence[dict[str, Any]],
    *,
    test_fraction: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    if not 0.0 < test_fraction < 1.0:
        raise ValueError("test_fraction must be in (0, 1)")

    decorated = [(_event_sort_date(ev), idx, ev) for idx, ev in enumerate(events)]
    decorated.sort(key=lambda item: (item[0], item[1]))
    ordered = [item[2] for item in decorated]
    dates = [item[0] for item in decorated]
    n = len(ordered)
    target_test = max(1, min(n - 1, int(round(n * test_fraction))))
    nominal_idx = n - target_test

    split_idx = nominal_idx
    strict_disjoint = False

    if dates[nominal_idx - 1] < dates[nominal_idx]:
        split_idx = nominal_idx
        strict_disjoint = True
    else:
        boundary_date = dates[nominal_idx]
        left_idx = nominal_idx
        while left_idx > 0 and dates[left_idx - 1] == boundary_date:
            left_idx -= 1
        right_idx = nominal_idx
        while right_idx < n and dates[right_idx] == boundary_date:
            right_idx += 1

        candidates: list[int] = []
        if left_idx >= 2 and (n - left_idx) >= 1:
            candidates.append(left_idx)
        if right_idx <= n - 1 and right_idx >= 2:
            candidates.append(right_idx)

        if candidates:
            # Prefer strict date separation closest to requested test_fraction;
            # tie-break toward keeping more training rows.
            split_idx = min(
                candidates,
                key=lambda cand: (abs((n - cand) - target_test), -cand),
            )
            strict_disjoint = dates[split_idx - 1] < dates[split_idx]

    train = ordered[:split_idx]
    test = ordered[split_idx:]
    train_dates = [d for d in dates[:split_idx] if d]
    test_dates = [d for d in dates[split_idx:] if d]

    split_info = {
        "n_train": len(train),
        "n_test": len(test),
        "test_fraction_requested": float(test_fraction),
        "test_fraction_actual": len(test) / n if n else 0.0,
        "train_min_date": min(train_dates) if train_dates else None,
        "train_max_date": max(train_dates) if train_dates else None,
        "test_min_date": min(test_dates) if test_dates else None,
        "test_max_date": max(test_dates) if test_dates else None,
        "strict_disjoint_dates": strict_disjoint,
    }
    return train, test, split_info


@dataclass
class EditDeltaModel:
    """Regularized LightGBM binary classifier + Huber regressor for edit rank outcomes."""

    feature_names: tuple[str, ...] = NUMERIC_DIFF_FEATURES
    improve_threshold: float = 2.0
    classifier_model_str: str | None = None
    regressor_model_str: str | None = None
    constant_improve_prob: float | None = None
    constant_rank_delta: float | None = None
    n_train: int = 0
    train_min_date: str | None = None
    train_max_date: str | None = None
    classifier_gain: dict[str, float] = field(default_factory=dict)
    regressor_gain: dict[str, float] = field(default_factory=dict)
    _cls_booster: Any = field(default=None, init=False, repr=False, compare=False)
    _reg_booster: Any = field(default=None, init=False, repr=False, compare=False)

    @classmethod
    def fit(
        cls,
        train_events: Sequence[Mapping[str, Any]],
        *,
        improve_threshold: float = 2.0,
        feature_names: Sequence[str] = NUMERIC_DIFF_FEATURES,
        num_boost_round: int = 40,
        seed: int = DEFAULT_SEED,
    ) -> EditDeltaModel:
        import lightgbm as lgb

        filtered = [ev for ev in train_events if not is_excluded_event(ev)]
        if not filtered:
            raise ValueError("Cannot fit EditDeltaModel with 0 non-excluded training events.")

        names = tuple(feature_names)
        X = np.vstack([extract_event_features(ev, feature_names=names) for ev in filtered])
        deltas = np.asarray(
            [_to_finite_float(ev.get("rank_delta")) for ev in filtered],
            dtype=np.float64,
        )
        if not np.all(np.isfinite(deltas)):
            raise ValueError("All training events must have finite rank_delta.")
        y_cls = (deltas >= improve_threshold).astype(np.int32)

        dates = [_event_sort_date(ev) for ev in filtered]
        non_empty_dates = [d for d in dates if d]
        train_min_date = min(non_empty_dates) if non_empty_dates else None
        train_max_date = max(non_empty_dates) if non_empty_dates else None

        base_params = {
            **_LGB_BASE_PARAMS,
            "seed": int(seed),
            "feature_fraction_seed": int(seed),
            "bagging_seed": int(seed),
        }

        cls_model_str: str | None = None
        constant_prob: float | None = None
        cls_gain_map = {name: 0.0 for name in names}
        cls_booster = None

        if len(np.unique(y_cls)) >= 2:
            cls_params = {**base_params, "objective": "binary"}
            ds_cls = lgb.Dataset(X, label=y_cls, feature_name=list(names), free_raw_data=False)
            cls_booster = lgb.train(cls_params, ds_cls, num_boost_round=num_boost_round)
            cls_model_str = cls_booster.model_to_string()
            gains = cls_booster.feature_importance(importance_type="gain")
            cls_gain_map = {name: float(val) for name, val in zip(names, gains)}
        else:
            constant_prob = float(np.mean(y_cls))

        reg_model_str: str | None = None
        constant_delta: float | None = None
        reg_gain_map = {name: 0.0 for name in names}
        reg_booster = None

        if len(deltas) >= 2:
            reg_params = {**base_params, "objective": "huber", "alpha": 1.5}
            ds_reg = lgb.Dataset(X, label=deltas, feature_name=list(names), free_raw_data=False)
            reg_booster = lgb.train(reg_params, ds_reg, num_boost_round=num_boost_round)
            reg_model_str = reg_booster.model_to_string()
            gains = reg_booster.feature_importance(importance_type="gain")
            reg_gain_map = {name: float(val) for name, val in zip(names, gains)}
        else:
            constant_delta = float(np.mean(deltas))

        instance = cls(
            feature_names=names,
            improve_threshold=float(improve_threshold),
            classifier_model_str=cls_model_str,
            regressor_model_str=reg_model_str,
            constant_improve_prob=constant_prob,
            constant_rank_delta=constant_delta,
            n_train=len(filtered),
            train_min_date=train_min_date,
            train_max_date=train_max_date,
            classifier_gain=cls_gain_map,
            regressor_gain=reg_gain_map,
        )
        instance._cls_booster = cls_booster
        instance._reg_booster = reg_booster
        return instance

    def _ensure_boosters(self) -> None:
        import lightgbm as lgb

        if self._cls_booster is None and self.classifier_model_str:
            self._cls_booster = lgb.Booster(model_str=self.classifier_model_str)
        if self._reg_booster is None and self.regressor_model_str:
            self._reg_booster = lgb.Booster(model_str=self.regressor_model_str)

    def predict_matrix(self, X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        self._ensure_boosters()
        n = len(X)
        if n == 0:
            return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)

        if self._cls_booster is not None:
            probs = np.asarray(self._cls_booster.predict(X, num_threads=1), dtype=np.float64)
            probs = np.clip(probs, 0.0, 1.0)
        else:
            fill = 0.0 if self.constant_improve_prob is None else float(self.constant_improve_prob)
            probs = np.full(n, fill, dtype=np.float64)

        if self._reg_booster is not None:
            deltas = np.asarray(self._reg_booster.predict(X, num_threads=1), dtype=np.float64)
        else:
            fill = 0.0 if self.constant_rank_delta is None else float(self.constant_rank_delta)
            deltas = np.full(n, fill, dtype=np.float64)

        return probs, deltas

    def predict_one(
        self,
        diff_features: Mapping[str, Any] | str | None,
        *,
        pre_edit_rank: float | None = None,
    ) -> dict[str, Any]:
        vec = extract_diff_feature_vector(
            diff_features,
            pre_edit_rank=pre_edit_rank,
            feature_names=self.feature_names,
        ).reshape(1, -1)
        probs, deltas = self.predict_matrix(vec)
        return {
            "predicted_improve_prob": float(probs[0]),
            "predicted_rank_delta": float(deltas[0]),
            "label": "PREDICTED",
        }

    def to_bundle(self) -> dict[str, Any]:
        return {
            "feature_names": list(self.feature_names),
            "improve_threshold": float(self.improve_threshold),
            "classifier_model_str": self.classifier_model_str,
            "regressor_model_str": self.regressor_model_str,
            "constant_improve_prob": self.constant_improve_prob,
            "constant_rank_delta": self.constant_rank_delta,
            "n_train": int(self.n_train),
            "train_min_date": self.train_min_date,
            "train_max_date": self.train_max_date,
            "classifier_gain": dict(self.classifier_gain),
            "regressor_gain": dict(self.regressor_gain),
        }

    @classmethod
    def from_bundle(cls, bundle: Mapping[str, Any]) -> EditDeltaModel:
        return cls(
            feature_names=tuple(bundle.get("feature_names") or NUMERIC_DIFF_FEATURES),
            improve_threshold=float(bundle.get("improve_threshold", 2.0)),
            classifier_model_str=bundle.get("classifier_model_str"),
            regressor_model_str=bundle.get("regressor_model_str"),
            constant_improve_prob=bundle.get("constant_improve_prob"),
            constant_rank_delta=bundle.get("constant_rank_delta"),
            n_train=int(bundle.get("n_train", 0)),
            train_min_date=bundle.get("train_min_date"),
            train_max_date=bundle.get("train_max_date"),
            classifier_gain=dict(bundle.get("classifier_gain") or {}),
            regressor_gain=dict(bundle.get("regressor_gain") or {}),
        )


def predict_edit_outcome(
    model_bundle: Mapping[str, Any] | EditDeltaModel,
    diff_features: Mapping[str, Any] | str | None,
    *,
    pre_edit_rank: float | None = None,
) -> dict[str, Any]:
    """Predict improvement probability and expected rank delta for one candidate edit."""
    if model_bundle is None:
        raise ValueError("model_bundle is None; model could not be trained on insufficient data.")
    model = model_bundle if isinstance(model_bundle, EditDeltaModel) else EditDeltaModel.from_bundle(model_bundle)
    return model.predict_one(diff_features, pre_edit_rank=pre_edit_rank)


def _compute_regression_and_ranking_metrics(
    actual_deltas: np.ndarray,
    pred_probs: np.ndarray,
    pred_deltas: np.ndarray,
    *,
    improve_threshold: float,
) -> dict[str, Any]:
    n = len(actual_deltas)
    if n == 0:
        return {
            "n": 0,
            "n_positives": 0,
            "n_negatives": 0,
            "roc_auc": None,
            "precision_at_top_quartile": None,
            "mae": None,
            "baseline_mae": None,
            "directional_accuracy": None,
            "directional_accuracy_movers": None,
            "n_direction_eval": 0,
            "n_direction_ties": 0,
        }

    y_bin = actual_deltas >= improve_threshold
    roc_auc = _roc_auc(pred_probs, y_bin)

    k_top = max(1, math.ceil(0.25 * n))
    order = sorted(range(n), key=lambda i: (-float(pred_probs[i]), -float(pred_deltas[i]), i))
    top_idx = order[:k_top]
    precision_top_q = float(np.mean(y_bin[top_idx]))

    mae = float(np.mean(np.abs(pred_deltas - actual_deltas)))
    baseline_mae = float(np.mean(np.abs(actual_deltas)))

    # Directional accuracy on non-zero rank movements; ties counted cleanly as not correct.
    nz_indices = [i for i in range(n) if abs(float(actual_deltas[i])) > _TIE_EPS]
    n_ties = 0
    n_dir_correct = 0
    for i in nz_indices:
        p_sign = _sign(float(pred_deltas[i]))
        a_sign = _sign(float(actual_deltas[i]))
        if p_sign == 0:
            n_ties += 1
        elif p_sign == a_sign:
            n_dir_correct += 1
    dir_acc = (n_dir_correct / len(nz_indices)) if nz_indices else None

    mover_indices = [i for i in range(n) if abs(float(actual_deltas[i])) >= improve_threshold]
    n_mover_correct = sum(
        1
        for i in mover_indices
        if _sign(float(pred_deltas[i])) != 0 and _sign(float(pred_deltas[i])) == _sign(float(actual_deltas[i]))
    )
    dir_acc_movers = (n_mover_correct / len(mover_indices)) if mover_indices else None

    return {
        "n": int(n),
        "n_positives": int(np.sum(y_bin)),
        "n_negatives": int(np.sum(~y_bin)),
        "roc_auc": roc_auc,
        "precision_at_top_quartile": precision_top_q,
        "mae": mae,
        "baseline_mae": baseline_mae,
        "directional_accuracy": dir_acc,
        "directional_accuracy_movers": dir_acc_movers,
        "n_direction_eval": len(nz_indices),
        "n_direction_ties": n_ties,
    }


def _category_breakdown(
    events: Sequence[Mapping[str, Any]],
    *,
    improve_threshold: float,
) -> list[dict[str, Any]]:
    grouped: dict[str, list[float]] = defaultdict(list)
    for ev in events:
        delta = _to_finite_float(ev.get("rank_delta"))
        if delta is None:
            continue
        category = str(ev.get("edit_category") or "").strip() or "uncategorized"
        grouped[category].append(delta)

    rows: list[dict[str, Any]] = []
    for category, deltas in grouped.items():
        arr = np.asarray(deltas, dtype=np.float64)
        n_wins = int(np.sum(arr >= improve_threshold))
        rows.append(
            {
                "edit_category": category,
                "count": len(deltas),
                "n_wins": n_wins,
                "win_rate": float(n_wins / len(deltas)),
                "mean_rank_delta": float(np.mean(arr)),
                "median_rank_delta": float(np.median(arr)),
                "label": "REAL",
            }
        )
    rows.sort(key=lambda r: (-r["count"], -r["mean_rank_delta"], r["edit_category"]))
    return rows


def _feature_importance_rows(model: EditDeltaModel) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    total_gain = 0.0
    for name in model.feature_names:
        cg = float(model.classifier_gain.get(name, 0.0))
        rg = float(model.regressor_gain.get(name, 0.0))
        combined = cg + rg
        total_gain += combined
        rows.append(
            {
                "feature": name,
                "gain": combined,
                "classifier_gain": cg,
                "regressor_gain": rg,
            }
        )
    for row in rows:
        row["gain_share"] = (row["gain"] / total_gain) if total_gain > 0.0 else 0.0
    rows.sort(key=lambda r: (-r["gain"], r["feature"]))
    return rows


def _domain_evaluation_slice(
    train_events: Sequence[Mapping[str, Any]],
    test_events: Sequence[Mapping[str, Any]],
    actual_deltas: np.ndarray,
    pred_probs: np.ndarray,
    pred_deltas: np.ndarray,
    *,
    improve_threshold: float,
) -> dict[str, Any]:
    train_domains = {
        _extract_host(ev.get("domain") or ev.get("url") or "")
        for ev in train_events
    }
    train_domains.discard("")

    test_domains = [_extract_host(ev.get("domain") or ev.get("url") or "") for ev in test_events]
    seen_mask = np.asarray([bool(d and d in train_domains) for d in test_domains], dtype=bool)
    unseen_mask = ~seen_mask

    unseen_metrics = _compute_regression_and_ranking_metrics(
        actual_deltas[unseen_mask],
        pred_probs[unseen_mask],
        pred_deltas[unseen_mask],
        improve_threshold=improve_threshold,
    )
    seen_metrics = _compute_regression_and_ranking_metrics(
        actual_deltas[seen_mask],
        pred_probs[seen_mask],
        pred_deltas[seen_mask],
        improve_threshold=improve_threshold,
    )

    by_domain: dict[str, list[int]] = defaultdict(list)
    for idx, dom in enumerate(test_domains):
        by_domain[dom or "unknown"].append(idx)

    per_domain: list[dict[str, Any]] = []
    for dom, indices in sorted(by_domain.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        idx_arr = np.asarray(indices, dtype=np.int64)
        dom_actual = actual_deltas[idx_arr]
        dom_pred = pred_deltas[idx_arr]
        per_domain.append(
            {
                "domain": dom,
                "in_train": dom in train_domains,
                "count": len(indices),
                "mean_actual_delta": float(np.mean(dom_actual)),
                "mean_predicted_delta": float(np.mean(dom_pred)),
                "mae": float(np.mean(np.abs(dom_pred - dom_actual))),
            }
        )

    unseen_domain_names = sorted({dom or "unknown" for dom, unseen in zip(test_domains, unseen_mask) if unseen})
    seen_domain_names = sorted({dom for dom, seen in zip(test_domains, seen_mask) if seen})

    return {
        "n_train_domains": len(train_domains),
        "n_test_domains": len(by_domain),
        "n_unseen_domain_events": int(np.sum(unseen_mask)),
        "n_seen_domain_events": int(np.sum(seen_mask)),
        "unseen_domains": unseen_domain_names,
        "seen_domains": seen_domain_names,
        "unseen_domain_metrics": unseen_metrics,
        "seen_domain_metrics": seen_metrics,
        "per_domain": per_domain,
    }


def train_and_eval_edit_delta(
    events: Sequence[Mapping[str, Any]],
    *,
    improve_threshold: float = 2.0,
    test_fraction: float = 0.25,
) -> dict[str, Any]:
    """Benchmark B: strict temporal train/test evaluation of LightGBM edit outcome models.

    Hard-excludes `EXCLUDED_SITES`, core update rows, domain-wide shifts, and rows
    without `rank_delta`. Refuses to emit model accuracy metrics when fewer than
    `MIN_CLEAN_EVENTS` (12) clean events are available.
    """
    clean = filter_clean_edit_events(events)
    category_breakdown = _category_breakdown(clean, improve_threshold=improve_threshold)

    if len(clean) < MIN_CLEAN_EVENTS:
        return {
            "measured": False,
            "label": "PREDICTED",
            "n_input": len(events),
            "n_clean": len(clean),
            "improve_threshold": float(improve_threshold),
            "metrics": {},
            "split": {
                "n_train": 0,
                "n_test": 0,
                "test_fraction_requested": float(test_fraction),
                "strict_disjoint_dates": False,
            },
            "domain_slice": {},
            "category_breakdown": category_breakdown,
            "feature_importances": [],
            "model_bundle": None,
            "note": (
                f"NOT MEASURED: only {len(clean)} clean edit events available "
                f"(minimum {MIN_CLEAN_EVENTS} required to avoid overfitting and fake metrics)."
            ),
        }

    train_events, test_events, split_info = _temporal_split(clean, test_fraction=test_fraction)
    model = EditDeltaModel.fit(train_events, improve_threshold=improve_threshold)

    X_test = np.vstack([extract_event_features(ev, feature_names=model.feature_names) for ev in test_events])
    actual_test = np.asarray(
        [_to_finite_float(ev.get("rank_delta")) for ev in test_events],
        dtype=np.float64,
    )
    pred_probs, pred_deltas = model.predict_matrix(X_test)

    eval_metrics = _compute_regression_and_ranking_metrics(
        actual_test,
        pred_probs,
        pred_deltas,
        improve_threshold=improve_threshold,
    )
    metrics = {
        "roc_auc": eval_metrics["roc_auc"],
        "precision_at_top_quartile": eval_metrics["precision_at_top_quartile"],
        "mae": eval_metrics["mae"],
        "baseline_mae": eval_metrics["baseline_mae"],
        "directional_accuracy": eval_metrics["directional_accuracy"],
        "directional_accuracy_movers": eval_metrics["directional_accuracy_movers"],
        "n_train": split_info["n_train"],
        "n_test": split_info["n_test"],
        "n_test_positives": eval_metrics["n_positives"],
        "n_test_negatives": eval_metrics["n_negatives"],
        "n_direction_eval": eval_metrics["n_direction_eval"],
        "n_direction_ties": eval_metrics["n_direction_ties"],
        "improve_threshold": float(improve_threshold),
    }

    domain_slice = _domain_evaluation_slice(
        train_events,
        test_events,
        actual_test,
        pred_probs,
        pred_deltas,
        improve_threshold=improve_threshold,
    )
    importances = _feature_importance_rows(model)

    date_note = (
        f"strict disjoint cutoff ({split_info['train_max_date']} < {split_info['test_min_date']})"
        if split_info["strict_disjoint_dates"]
        else f"temporal order cutoff ({split_info['train_max_date']} <= {split_info['test_min_date']})"
    )
    note = (
        f"PREDICTED temporal holdout evaluation on {split_info['n_test']} newest clean edits "
        f"after training on {split_info['n_train']} older clean edits ({date_note}). "
        "Empirical category breakdown rows are REAL observations."
    )

    return {
        "measured": True,
        "label": "PREDICTED",
        "n_input": len(events),
        "n_clean": len(clean),
        "improve_threshold": float(improve_threshold),
        "metrics": metrics,
        "split": split_info,
        "domain_slice": domain_slice,
        "category_breakdown": category_breakdown,
        "feature_importances": importances,
        "model_bundle": model.to_bundle(),
        "note": note,
    }


def _fmt(value: float | None, digits: int = 3) -> str:
    if value is None:
        return "n/a"
    return f"{value:.{digits}f}"


def render_edit_findings_markdown(report: Mapping[str, Any]) -> str:
    """Render a `docs/EDIT_OUTCOME_FINDINGS.md` report with REAL vs PREDICTED labels."""
    lines: list[str] = [
        "# Edit Outcome Findings",
        "",
        "Observed rank changes and category outcomes are REAL Google measurements.",
        "Model scores, probabilities, predicted rank deltas, and holdout metrics are PREDICTED.",
        f"Excluded sites never enter training or evaluation: {', '.join(sorted(EXCLUDED_SITES))}.",
        "",
    ]

    benchmark_a = report.get("benchmark_a")
    if isinstance(benchmark_a, Mapping):
        lines.extend(
            [
                "## Benchmark A: Counterfactual Ranker Score Deltas (PREDICTED)",
                "",
                f"- Answered events: {benchmark_a.get('n_answered', 0)} "
                f"(movers: {benchmark_a.get('n_movers', 0)}, controls: {benchmark_a.get('n_controls', 0)}, "
                f"ties: {benchmark_a.get('n_ties', 0)})",
                f"- Directional accuracy (PREDICTED): {_fmt(benchmark_a.get('directional_accuracy'))}",
                f"- Climber vs control ROC-AUC (PREDICTED): {_fmt(benchmark_a.get('climber_vs_control_auc'))}",
                "",
            ]
        )

    measured = bool(report.get("measured"))
    lines.append("## Benchmark B: Temporal Edit Delta Model (PREDICTED)")
    lines.append("")
    if not measured:
        lines.append(f"- Status: NOT MEASURED (clean events: {report.get('n_clean', 0)})")
        if report.get("note"):
            lines.append(f"- Note: {report['note']}")
        lines.append("")
    else:
        split = report.get("split") or {}
        metrics = report.get("metrics") or {}
        lines.extend(
            [
                f"- Clean events: {report.get('n_clean', 0)} "
                f"(train: {split.get('n_train', 0)}, test: {split.get('n_test', 0)})",
                f"- Temporal window: train up to `{split.get('train_max_date')}`, "
                f"test from `{split.get('test_min_date')}` "
                f"(strictly disjoint dates: {split.get('strict_disjoint_dates')})",
                f"- Improvement threshold: +{report.get('improve_threshold', 2.0):.1f} positions",
                "",
                "| Metric | Value | Label |",
                "| --- | --- | --- |",
                f"| Held-out ROC-AUC | {_fmt(metrics.get('roc_auc'))} | PREDICTED |",
                f"| Precision at top quartile | {_fmt(metrics.get('precision_at_top_quartile'))} | PREDICTED |",
                f"| Huber MAE (positions) | {_fmt(metrics.get('mae'))} | PREDICTED |",
                f"| Zero-change baseline MAE | {_fmt(metrics.get('baseline_mae'))} | REAL baseline |",
                f"| Directional accuracy | {_fmt(metrics.get('directional_accuracy'))} | PREDICTED |",
                f"| Directional accuracy (movers) | {_fmt(metrics.get('directional_accuracy_movers'))} | PREDICTED |",
                "",
            ]
        )

        domain_slice = report.get("domain_slice") or {}
        if domain_slice:
            unseen = domain_slice.get("unseen_domain_metrics") or {}
            seen = domain_slice.get("seen_domain_metrics") or {}
            lines.extend(
                [
                    "### Held-Out Domain Evaluation Slice (PREDICTED)",
                    "",
                    f"- Train domains: {domain_slice.get('n_train_domains', 0)}, "
                    f"Test domains: {domain_slice.get('n_test_domains', 0)}",
                    f"- Unseen-domain test events: {domain_slice.get('n_unseen_domain_events', 0)} "
                    f"(ROC-AUC: {_fmt(unseen.get('roc_auc'))}, "
                    f"MAE: {_fmt(unseen.get('mae'))}, "
                    f"baseline MAE: {_fmt(unseen.get('baseline_mae'))}, "
                    f"directional: {_fmt(unseen.get('directional_accuracy'))})",
                    f"- Seen-domain test events: {domain_slice.get('n_seen_domain_events', 0)} "
                    f"(ROC-AUC: {_fmt(seen.get('roc_auc'))}, "
                    f"MAE: {_fmt(seen.get('mae'))}, "
                    f"baseline MAE: {_fmt(seen.get('baseline_mae'))}, "
                    f"directional: {_fmt(seen.get('directional_accuracy'))})",
                    "",
                ]
            )

    categories = report.get("category_breakdown") or []
    lines.append("## Empirical Edit Outcomes by Category (REAL)")
    lines.append("")
    if categories:
        lines.extend(
            [
                "| Edit Category | Count | Mean Rank Delta | Win Rate | Label |",
                "| --- | ---: | ---: | ---: | --- |",
            ]
        )
        for row in categories:
            lines.append(
                f"| {row['edit_category']} | {row['count']} | "
                f"{_fmt(row.get('mean_rank_delta'), 2)} | "
                f"{_fmt(row.get('win_rate'), 3)} | {row.get('label', 'REAL')} |"
            )
    else:
        lines.append("No clean empirical edit events available.")
    lines.append("")

    importances = report.get("feature_importances") or []
    if importances:
        lines.extend(
            [
                "## Top Feature Importances by Gain (PREDICTED Model)",
                "",
                "| Feature | Total Gain | Classifier Gain | Regressor Gain | Share |",
                "| --- | ---: | ---: | ---: | ---: |",
            ]
        )
        for row in importances[:10]:
            if row["gain"] <= 0.0 and row is not importances[0]:
                continue
            lines.append(
                f"| `{row['feature']}` | {row['gain']:.3f} | "
                f"{row['classifier_gain']:.3f} | {row['regressor_gain']:.3f} | "
                f"{row['gain_share']:.3f} |"
            )
        lines.append("")

    if report.get("note"):
        lines.extend(["## Notes", "", str(report["note"]), ""])

    return "\n".join(lines)
