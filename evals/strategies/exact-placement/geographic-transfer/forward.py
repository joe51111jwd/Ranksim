"""Frozen 2022 external forward benchmark. No live search/API credentials or RankSim data."""

import collections
import csv
import gzip
import hashlib
import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("RANKSIM_FORWARD_DATA_DIR", HERE)).resolve()
SOURCES = {r["file"]: r for r in json.loads((HERE / "verified_files.json").read_text())}
SEED = 20261130
K = 5


def normal(value):
    return " ".join(value.casefold().split())


@lru_cache(maxsize=50000)
def stable(value):
    return int(hashlib.sha256(value.encode()).hexdigest()[:8], 16)


@lru_cache(maxsize=45000)
def url_key(value):
    p = urlsplit(value)
    if p.scheme.lower() not in ("http", "https") or not p.hostname:
        return None
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path, p.query, ""))


@dataclass
class Board:
    top: tuple
    seen: set


def read_day(day):
    file = ROOT / f"07-{day:02d}-22-PM-organic-links.csv"
    with file.open("rb") as source:
        if (
            hashlib.file_digest(source, "sha256").hexdigest()
            != SOURCES[file.name]["sha256_original_csv"]
        ):
            raise ValueError(f"Incorrect source digest for {file.name}")
    pages = {}
    with file.open(encoding="utf-8", newline="") as f:
        rows = csv.reader(f)
        hdr = next(rows)
        assert [normal(x) for x in hdr[:6]] == [
            "state",
            "city",
            "query",
            "domain",
            "link",
            "position",
        ], hdr
        for line in rows:
            if len(line) < 6:
                continue
            state, city, q, _, link, pos = line[:6]
            q = normal(q)
            if stable(q) % 10:
                continue
            place = normal(state) + "|" + normal(city)
            try:
                r = int(pos)
                u = url_key(link)
            except ValueError:
                continue
            if r <= 0 or not u:
                continue
            slots, seen = pages.setdefault((q, place), ({}, set()))
            seen.add(u)
            if r <= K:
                last = slots.setdefault(r, u)
                if last != u:
                    slots[r] = None
    boards = {}
    for key, (slots, seen) in pages.items():
        top = tuple(slots.get(i) for i in range(1, K + 1))
        if None not in top and len(set(top)) == K:
            boards[key] = Board(top, seen)
    return boards


def donor_tables(boards):
    observations = collections.Counter()
    rates = collections.defaultdict(dict)
    for (q, place), board in boards.items():
        if stable(place) % 2:
            continue
        observations[q] += 1
        for i, u in enumerate(board.top):
            rates[q].setdefault(u, np.zeros(K))[i] += 1
    return observations, rates


def predict_inputs(early, last):
    ne, he = donor_tables(early)
    nl, hl = donor_tables(last)
    boards = {}
    rows = []
    for q, place in sorted(early.keys() & last.keys()):
        if not stable(place) % 2 or ne[q] < 5 or nl[q] < 5:
            continue
        key = (q, place)
        prior = early[key].seen | last[key].seen
        old = last[key].top
        rates = hl[q]
        zero = np.zeros(K)
        nominees = sorted(rates.keys() - prior)
        # Only these observations, all strictly at or before forecast time,
        # take part in nominee/exit selection.
        departing = min(
            enumerate(old), key=lambda p: (float(rates.get(p[1], zero).sum()), -p[0])
        )[1]
        begin = len(rows)
        for u in nominees:
            now = rates[u]
            other = he[q].get(u, zero)
            X = np.concatenate([other / ne[q], now / nl[q]])
            peer = (np.r_[nl[q] - now.sum(), now] + 1) / (nl[q] + K + 1)
            rows.append((q, place, u, X, peer))
        boards[key] = dict(
            old=old, prior=prior, departing=departing, begin=begin, end=len(rows)
        )
    return rows, boards


def base_features(rows):
    return np.stack([r[3] for r in rows])


def outcomes(rows, truth):
    y = np.full(len(rows), -1, dtype=int)
    for i, (q, place, u, *_) in enumerate(rows):
        b = truth.get((q, place))
        if b is not None:
            y[i] = b.top.index(u) + 1 if u in b.top else 0
    return y


def fitted(train_rows, y):
    choose = y >= 0
    X = base_features(train_rows)[choose]
    scal = StandardScaler().fit(X)
    model = LogisticRegression(C=1, max_iter=2000, tol=1e-8).fit(
        scal.transform(X), y[choose]
    )
    assert np.array_equal(model.classes_, np.arange(6))
    assert max(model.n_iter_) < model.max_iter
    freq = (np.bincount(y[choose], minlength=6) + 1) / (choose.sum() + 6)
    return scal, model, freq


def paired_ci(g, Q):
    _, inverse = np.unique(Q, return_inverse=True)
    N = np.bincount(inverse)
    totals = np.bincount(inverse, weights=g)
    rng = np.random.default_rng(SEED)
    samples = rng.integers(len(N), size=(2000, len(N)))
    estimates = totals[samples].sum(axis=1) / N[samples].sum(axis=1)
    return np.quantile(estimates, [0.025, 0.975]).tolist()


def scalar_metrics(probs, y, no_positions=False):
    p = 1 - probs[:, 0]
    joint = probs.argmax(axis=1)
    event = y > 0
    calls = p >= 0.5
    hit = calls & event
    cond = probs[:, 1:].argmax(axis=1) + 1
    return dict(
        exact_including_outside=float((joint == y).mean()),
        entry_brier=float(np.mean((p - event) ** 2)),
        entry_average_precision=float(average_precision_score(event, p)),
        entry_calls=int(calls.sum()),
        entry_correct_calls=int(hit.sum()),
        entry_precision=float(hit.sum() / calls.sum()) if calls.any() else None,
        entry_recall=float(hit.sum() / event.sum()),
        exact_joint_rank_on_entrants=int(np.sum((joint == y) & event)),
        exact_conditional_rank_on_entrants=None
        if no_positions
        else int(np.sum((cond == y) & event)),
        conditional_rank_mae=None
        if no_positions
        else float(np.mean(np.abs(cond[event] - y[event]))),
    )


def grade_boards(boards, rows, truth, predictions):
    counts = collections.Counter()
    methods = {k: collections.Counter() for k in ["peer", "challenger"]}
    for key, board in boards.items():
        if key not in truth:
            continue
        counts["graded_boards"] += 1
        real = truth[key].top
        old = board["old"]
        counts["persistence_full_order_exact"] += real == old
        counts["persistence_identical_set"] += set(real) == set(old)
        added = set(real) - set(old)
        dropped = set(old) - set(real)
        new = set(real) - board["prior"]
        candidates = [r[2] for r in rows[board["begin"] : board["end"]]]
        counts["actual_locally_new"] += len(new)
        counts["nominated_locally_new"] += len(new.intersection(candidates))
        if len(added) != 1 or len(dropped) != 1:
            continue
        counts["single_replacements"] += 1
        newcomer, was_out = next(iter(added)), next(iter(dropped))
        if newcomer not in new:
            continue
        counts["single_new_replacements"] += 1
        counts["single_new_nominated"] += newcomer in candidates
        counts["outgoing_peer_pick_correct"] += board["departing"] == was_out
        counts["outgoing_fifth_pick_correct"] += old[-1] == was_out
        if not candidates:
            continue
        counts["single_new_with_any_nominee"] += 1
        for k, tallies in methods.items():
            P = predictions[k][board["begin"] : board["end"]]
            ix = int(np.argmax(1 - P[:, 0]))
            candidate = candidates[ix]
            rank = int(P[ix, 1:].argmax() + 1)
            correct = candidate == newcomer
            tallies["incoming_correct"] += int(correct)
            tallies["incoming_and_rank_correct"] += int(
                correct and rank == real.index(newcomer) + 1
            )
            tallies["complete_incoming_rank_outgoing_correct"] += int(
                correct
                and rank == real.index(newcomer) + 1
                and board["departing"] == was_out
            )
    return {"counts": dict(counts), "methods": {k: dict(c) for k, c in methods.items()}}


def main():
    design = hashlib.sha256((HERE / "DESIGN.md").read_bytes()).hexdigest()
    assert design == "96dacec9ca3c0d7d9acbcea9565eb56228d36725aabceafbe6598fc1824bdf72"
    import time

    def stamp(msg):
        print(time.strftime("%H:%M:%S"), msg, flush=True)

    first, second, training_truth = (read_day(d) for d in (10, 11, 12))
    train_rows, train_boards = predict_inputs(first, second)
    train_y = outcomes(train_rows, training_truth)
    scal, model, prior = fitted(train_rows, train_y)
    stamp("Training complete")
    early, last = (read_day(d) for d in (15, 16))
    test_rows, boards = predict_inputs(early, last)
    X = base_features(test_rows)
    predictions = {
        "outside": np.tile([1.0, 0, 0, 0, 0, 0], (len(X), 1)),
        "constant": np.tile(prior, (len(X), 1)),
        "peer": np.stack([r[4] for r in test_rows]),
        "challenger": model.predict_proba(scal.transform(X)),
    }
    # Save actual pre-outcome entrant/exit predictions (gzip mtime fixed), then grade.
    fn = ROOT / "predictions.jsonl.gz"
    with fn.open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as frozen:
        for key, board in sorted(boards.items()):
            records = []
            for i in range(board["begin"], board["end"]):
                records.append(
                    [
                        test_rows[i][2],
                        predictions["peer"][i].tolist(),
                        predictions["challenger"][i].tolist(),
                    ]
                )
            frozen.write(
                (
                    json.dumps(
                        [key, board["old"], board["departing"], records],
                        separators=(",", ":"),
                    )
                    + "\n"
                ).encode()
            )
    predhash = hashlib.sha256(fn.read_bytes()).hexdigest()
    stamp("Predictions frozen " + predhash)
    truth = read_day(17)
    ys = outcomes(test_rows, truth)
    covered = ys >= 0
    y = ys[covered]
    event = y > 0
    q = np.asarray([r[0] for r in test_rows])[covered]
    slices = {k: v[covered] for k, v in predictions.items()}
    result = dict(
        design_sha256=design,
        predictions_sha256=predhash,
        source="https://doi.org/10.7910/DVN/YFAH9X",
        schedule={
            "train_inputs": ["2022-07-10 PM", "2022-07-11 PM"],
            "train_outcome": "2022-07-12 PM",
            "test_inputs": ["2022-07-15 PM", "2022-07-16 PM"],
            "test_outcome": "2022-07-17 PM",
        },
        train={
            "boards_predicted": len(train_boards),
            "boards_with_outcome": len(train_boards.keys() & training_truth.keys()),
            "nominees_with_outcome": int((train_y >= 0).sum()),
            "appeared": int((train_y > 0).sum()),
        },
        test={
            "eligible_boards_before_outcome": len(boards),
            "boards_with_outcome": len(boards.keys() & truth.keys()),
            "nominees_before_outcome": len(test_rows),
            "nominees_with_outcome": len(y),
            "appeared": int(event.sum()),
            "outside": int((~event).sum()),
            "queries_with_graded_nominees": len(set(q)),
            "target_cities_with_graded_nominees": len(
                {r[1] for r, z in zip(test_rows, ys) if z >= 0}
            ),
            "slot_counts": np.bincount(y, minlength=6).tolist(),
        },
        methods={
            k: scalar_metrics(v, y, no_positions=k == "outside")
            for k, v in slices.items()
        },
        displacement=grade_boards(boards, test_rows, truth, predictions),
    )
    result["brier_gain"] = {}
    for b in ("constant", "peer"):
        diff = ((1 - slices[b][:, 0] - event) ** 2) - (
            (1 - slices["challenger"][:, 0] - event) ** 2
        )
        result["brier_gain"][b] = {
            "absolute": float(diff.mean()),
            "ci95_query": paired_ci(diff, q),
        }
    (ROOT / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    with threadpool_limits(limits=2):
        main()
