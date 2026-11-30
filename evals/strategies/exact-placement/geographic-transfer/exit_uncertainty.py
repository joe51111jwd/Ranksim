"""Post-hoc uncertainty on the prespecified outgoing-rival comparison. No refit."""

import gzip
import hashlib
import json

import numpy as np

from forward import ROOT, paired_ci, read_day


def summarize():
    expected = json.loads((ROOT / "result.json").read_text())
    forecasts = ROOT / "predictions.jsonl.gz"
    with forecasts.open("rb") as stream:
        if (
            hashlib.file_digest(stream, "sha256").hexdigest()
            != expected["predictions_sha256"]
        ):
            raise ValueError(
                "The saved forecasts differ from those graded in result.json."
            )
    earlier, latest, outcome = (read_day(day) for day in (15, 16, 17))
    gains, queries, places = [], [], []
    peer_correct = fifth_correct = 0
    with gzip.open(forecasts, "rt") as stream:
        for line in stream:
            key, old, peer_exit, _ = json.loads(line)
            key = tuple(key)
            if key not in outcome:
                continue
            actual = set(outcome[key].top)
            incoming, outgoing = actual.difference(old), set(old).difference(actual)
            if len(incoming) != 1 or len(outgoing) != 1:
                continue
            if incoming & (earlier[key].seen | latest[key].seen):
                continue
            left = outgoing.pop()
            peer_hit, fifth_hit = int(peer_exit == left), int(old[-1] == left)
            peer_correct += peer_hit
            fifth_correct += fifth_hit
            gains.append(peer_hit - fifth_hit)
            queries.append(key[0])
            places.append(key[1])
    counts = expected["displacement"]["counts"]
    assert (len(gains), peer_correct, fifth_correct) == (
        counts["single_new_replacements"],
        counts["outgoing_peer_pick_correct"],
        counts["outgoing_fifth_pick_correct"],
    )
    return {
        "boards": len(gains),
        "queries": len(set(queries)),
        "locations": len(set(places)),
        "peer_correct": peer_correct,
        "fifth_correct": fifth_correct,
        "only_peer_correct": gains.count(1),
        "only_fifth_correct": gains.count(-1),
        "paired_difference": float(np.mean(gains)),
        "ci95_resampling_queries": paired_ci(np.array(gains), queries),
        "ci95_resampling_locations": paired_ci(np.array(gains), places),
    }


if __name__ == "__main__":
    print(json.dumps(summarize(), indent=2))
