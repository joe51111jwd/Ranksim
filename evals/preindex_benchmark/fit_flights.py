"""Export the original five symmetric logistic models using only training-query outcomes."""

import argparse
import json
from pathlib import Path

import numpy as np
from benchmark import directed_pairs, fit_pair_ranker, load_boards, numeric_features

from aeo.ranksim.forecast.content import LexicalBackend
from aeo.ranksim.forecast.content_eval import FLIGHTS_ZIP_SHA256
from aeo.ranksim.preindex_flights import FEATURES


def export_models(archive):
    data, _ = load_boards(archive)
    train = data[~data.test].copy().reset_index(drop=True)
    scorer = LexicalBackend()
    x = np.asarray(
        [
            numeric_features(row, scorer) if row.usable else [np.nan] * len(FEATURES)
            for row in train.itertuples()
        ]
    )
    left, right, _ = directed_pairs(train)
    rank = train["rank"].to_numpy()
    valid = np.isfinite(x).all(axis=1)
    result = {
        "schema": "flight-pairwise-1",
        "scope": "Conditional ordering between observed flight-search results",
        "source_sha256": FLIGHTS_ZIP_SHA256,
        "features": list(FEATURES),
        "folds": {},
    }
    for fold in range(5):
        keep = valid & (train.fold.to_numpy() != fold)
        model, scale, training_pairs = fit_pair_ranker(x, left, right, rank, keep)
        result["folds"][str(fold)] = {
            "weights": (model.coef_[0] / scale).tolist(),
            "training_queries": int(train.loc[keep, "search"].nunique()),
            "training_directed_pairs": training_pairs,
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.out.write_text(json.dumps(export_models(args.archive), indent=2) + "\n")
