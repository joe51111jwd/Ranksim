"""Evaluate the fixed external experiment in DESIGN.md. Requires the project's dev extras."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.special import expit
from sklearn.linear_model import LogisticRegression

from aeo.ranksim.forecast.content import LexicalBackend
from aeo.ranksim.forecast.content_eval import (
    FLIGHTS_URL,
    FLIGHTS_ZIP_SHA256,
    load_flights,
    sha256_path,
)
from aeo.ranksim.preindex_flights import FEATURES, PublisherPage, features, stable_hash


def numeric_features(row, scorer):
    page = PublisherPage(url=row.url, title=row.title, h1=row.h1, meta=row.meta, body=row.body)
    return features(row.search, page, scorer) or [np.nan] * len(FEATURES)


def load_boards(path):
    if sha256_path(path) != FLIGHTS_ZIP_SHA256:
        raise ValueError("Input must be the pinned, single-file Kaggle archive")
    raw = load_flights(path)
    raw = raw[raw["rank"].between(1, 10) & raw["site"].ne("")].copy()
    duplicates = raw.duplicated(["search_id", "url"], keep=False)
    frame = raw[~duplicates].copy().reset_index(drop=True)
    frame["family"] = frame.site.str.split(".", regex=False).str[0]
    frame["fold"] = frame.family.map(stable_hash) % 5
    frame["test"] = frame.search.map(stable_hash) % 3 == 0
    return frame, int(duplicates.sum())


def directed_pairs(frame):
    ids, rivals = [], []
    for _, group in frame.groupby("search_id", sort=False):
        left, right = np.triu_indices(len(group), k=1)
        indices = group.index.to_numpy()
        a, b = indices[left], indices[right]
        ids.extend([*a, *b])
        rivals.extend([*b, *a])
    ids, rivals = np.array(ids), np.array(rivals)
    same_family = frame.family.to_numpy()[ids] == frame.family.to_numpy()[rivals]
    tied = frame["rank"].to_numpy()[ids] == frame["rank"].to_numpy()[rivals]
    ok = ~same_family & ~tied
    return ids[ok], rivals[ok], int(tied.sum())


def bootstrap_ratio(rows, column, cluster):
    agg = rows.groupby(cluster)[column].agg(["sum", "count"]).to_numpy()
    rng = np.random.default_rng(20261130)
    samples = agg[rng.integers(len(agg), size=(2000, len(agg)))].sum(axis=1)
    return np.quantile(samples[:, 0] / samples[:, 1], [0.025, 0.975]).tolist()


def by_target(calls):
    groups = calls.groupby("target")
    slot = pd.DataFrame(
        {
            "actual": 1 + groups["rival_ahead"].sum(),
            "lexical": 1 + groups["lex_ahead"].sum(),
            "candidate": 1 + groups["model_ahead"].sum(),
            "midpoint": 1 + groups.size() / 2,
        }
    )
    return {
        k: {
            "mean_absolute_error": float((slot[k] - slot.actual).abs().mean()),
            "within_one": float(((slot[k] - slot.actual).abs() <= 1).mean()),
        }
        for k in ["midpoint", "lexical", "candidate"]
    }


def summarize_pairs(calls):
    return {
        key: {
            "accuracy": float(calls[key].mean()),
            "query_interval": bootstrap_ratio(calls, key, "query"),
            "target_family_interval": bootstrap_ratio(calls, key, "family"),
        }
        for key in ["lex_hit", "model_hit", "gain"]
    }


def fit_pair_ranker(x, left, right, ranks, training_rows):
    allowed = training_rows[left] & training_rows[right]
    a, b = left[allowed], right[allowed]
    if not len(a):
        raise ValueError("A fold has no training comparisons")
    scale = np.std(x[training_rows], axis=0)
    scale[scale < 1e-9] = 1
    model = LogisticRegression(C=1, fit_intercept=False, solver="lbfgs", max_iter=1000, tol=1e-8)
    model.fit((x[a] - x[b]) / scale, ranks[a] < ranks[b])
    assert max(model.n_iter_) < model.max_iter
    return model, scale, len(a)


def evaluate(path):
    df, duplicate_rows = load_boards(path)
    scorer = LexicalBackend()
    x = np.asarray(
        [numeric_features(row, scorer) if row.usable else [np.nan] * len(FEATURES) for row in df.itertuples()],
        dtype=float,
    )
    a, b, tied = directed_pairs(df)
    rank = df["rank"].to_numpy()
    test = df.test.to_numpy()
    folds = df.fold.to_numpy()
    valid = np.isfinite(x).all(axis=1)
    supported = valid[a] & valid[b]
    outcome = rank[a] < rank[b]
    all_calls = []
    fits = []
    for fold in range(5):
        trainrow = ~test & (folds != fold) & valid
        select = test[a] & (folds[a] == fold) & supported
        if not select.any():
            continue
        model, scale, training_pairs = fit_pair_ranker(x, a, b, rank, trainrow)
        aa, bb = a[select], b[select]
        assert not set(df.family[trainrow]).intersection(df.family[aa])
        assert not set(df.search[trainrow]).intersection(df.search[aa])
        probs = expit(model.decision_function((x[aa] - x[bb]) / scale))
        y = outcome[select].astype(float)
        lexical = np.where(x[aa, 0] == x[bb, 0], 0.5, (x[aa, 0] > x[bb, 0]).astype(float))
        pred = np.where(probs == 0.5, 0.5, (probs > 0.5).astype(float))
        calls = pd.DataFrame(
            dict(
                target=aa,
                query=df.search.to_numpy()[aa],
                family=df.family.to_numpy()[aa],
                rival_ahead=1 - y,
                lex_ahead=1 - lexical,
                model_ahead=1 - pred,
                lex_hit=1 - np.abs(y - lexical),
                model_hit=1 - np.abs(y - pred),
                selective=(probs >= 0.75) | (probs <= 0.25),
            )
        )
        calls["gain"] = calls.model_hit - calls.lex_hit
        all_calls.append(calls)
        fits.append(dict(fold=fold, train_directed_pairs=training_pairs, test_directed_pairs=int(select.sum())))
    calls = pd.concat(all_calls, ignore_index=True)
    selective = calls[calls.selective]
    raw_test_pairs = int(test[a].sum())
    observed_per_target = pd.Series(a[test[a]]).value_counts()
    scored_per_target = calls.groupby("target").size()
    complete = scored_per_target == observed_per_target.reindex(scored_per_target.index)
    return dict(
        source=FLIGHTS_URL,
        source_sha256=FLIGHTS_ZIP_SHA256,
        features=FEATURES,
        split="Held-out whole query and target family across TLDs, all eligible rivals.",
        unique_queries_train=int(df.loc[~df.test, "search"].nunique()),
        unique_queries_test=int(df.loc[df.test, "search"].nunique()),
        country_boards_test=int(df.loc[df.test, "search_id"].nunique()),
        country_boards_scored=int(df.loc[calls.target.unique(), "search_id"].nunique()),
        test_families=int(df.loc[df.test, "family"].nunique()),
        scored_families=int(calls.family.nunique()),
        rows_in_train_query_boards=int((~test).sum()),
        rows_in_test_query_boards=int(test.sum()),
        scorable_targets=int(calls.target.nunique()),
        targets_with_every_cross_family_rival_scorable=int(complete.sum()),
        duplicate_board_url_rows_removed_all=duplicate_rows,
        directed_rank_ties_all=tied,
        observed_cross_family_directed_pairs=raw_test_pairs,
        scored_directed_pairs=len(calls),
        pair_coverage=len(calls) / raw_test_pairs,
        chance_on_pairs=0.5,
        pairs=summarize_pairs(calls),
        at_probability_075=dict(
            pairs=len(selective),
            fraction_all_test_pairs=len(selective) / raw_test_pairs,
            fraction_of_scorable=len(selective) / len(calls),
            queries=int(selective["query"].nunique()),
            families=int(selective.family.nunique()),
            metrics=summarize_pairs(selective) if len(selective) else {},
        ),
        slots_among_scorable_rivals=by_target(calls),
        fits=fits,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    doc = json.dumps(evaluate(args.archive), indent=2, allow_nan=False) + "\n"
    if args.out:
        args.out.write_text(doc)
    else:
        print(doc, end="")
