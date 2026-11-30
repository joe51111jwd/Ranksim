"""Frozen conditional domain insertion experiment. Python 3, scipy, numpy, libpsl."""

import argparse
import ast
import csv
import ctypes
import ctypes.util
import hashlib
import io
import json
import os
import re
import zipfile
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urldefrag, urlsplit

import numpy as np
from scipy.optimize import minimize
from scipy.special import logsumexp

BASE = Path(__file__).resolve().parent
ZIP_HASH = "8f3f045c4c5d54cbf6864e3df068a1b84b010260721e16b7685a71897839d201"
psl = ctypes.CDLL(ctypes.util.find_library("psl"))
psl.psl_builtin.restype = ctypes.c_void_p
psl.psl_registrable_domain.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
psl.psl_registrable_domain.restype = ctypes.c_char_p
ctx = psl.psl_builtin()
TOKEN = re.compile("[a-z0-9]+")
STOP = frozenset(
    "a an the of to for and with in on what who how do does did where is at or from are my has can".split()
)
SOCIAL = set(
    "youtube.com facebook.com instagram.com x.com twitter.com linkedin.com pinterest.com tiktok.com reddit.com quora.com".split()
)
REF = set(
    "wikipedia.org wikihow.com britannica.com imdb.com merriam-webster.com".split()
)


def hashint(s):
    return int(hashlib.sha256(s.encode()).hexdigest()[:8], 16)


def family(q):
    return " ".join(sorted(set(TOKEN.findall(q.lower()))))


@lru_cache(maxsize=200_000)
def site(url):
    host = urlsplit(url).hostname
    if not host:
        return ""
    host = host.lower().rstrip(".")
    result = psl.psl_registrable_domain(ctx, host.encode("idna"))
    return result.decode() if result else host


def held_site(s):
    return hashint("domain|" + s) % 5 == 0


def load(path, width):
    counts = Counter()
    boards = {}
    with zipfile.ZipFile(path) as z, z.open("benchmark_dataset_links.csv") as f:
        for row in csv.DictReader(io.TextIOWrapper(f)):
            if row["dataset"] != "ORCAS":
                continue
            counts["ORCAS"] += 1
            q = family(row["query"])
            if not q or hashint(q) % 2 == 0:
                continue
            counts["our_partition"] += 1
            if q in boards:
                counts["duplicate_family"] += 1
                continue
            try:
                urls = ast.literal_eval(row["links_serp"])
                if not isinstance(urls, list) or len(urls) < width:
                    counts["too_short"] += 1
                    continue
                urls = [urldefrag(u.strip())[0] for u in urls[:width]]
                if any(
                    urlsplit(u).scheme not in ("http", "https") or not site(u)
                    for u in urls
                ):
                    counts["invalid_url"] += 1
                    continue
                if len(urls) != len(set(urls)):
                    counts["duplicate_url"] += 1
                    continue
            except (SyntaxError, ValueError, TypeError, UnicodeError, AttributeError):
                counts["unparseable"] += 1
                continue
            boards[q] = urls
    return boards, counts


def prior(boards):
    result = defaultdict(lambda: [0, 0.0])
    for urls in boards.values():
        first = {}
        for i, url in enumerate(urls):
            first.setdefault(site(url), 1.0 - i / max(1, len(urls) - 1))
        for name, strength in first.items():
            result[name][0] += 1
            result[name][1] += strength
    return result


def url_features(q, url, authority, *, cold):
    u, name = urlsplit(url), site(url)
    qt = set(q.split()) - STOP
    brand = name.split(".")[0]
    brand_terms = set(TOKEN.findall(brand))
    brand_compact = "".join(TOKEN.findall(brand))
    brand_exact = len(brand_compact) >= 3 and brand_compact in qt
    brand_covered = len(brand_compact) >= 4 and (
        brand_terms <= qt
        or sum(len(t) for t in qt if len(t) > 1 and t in brand_compact)
        >= len(brand_compact)
    )
    parts = [s for s in u.path.split("/") if s]
    tokens = set(TOKEN.findall(unquote(u.path).lower()))
    n, strength = (0, 0.0) if cold else authority.get(name, (0, 0.0))
    home = not parts or (
        len(parts) == 1
        and parts[0].lower() in ("index.html", "index.php", "en", "en-us")
    )
    z = np.array(
        [
            brand_exact,
            brand_covered,
            home,
            (brand_exact or brand_covered) and home,
            len(tokens & qt) / max(1, len(qt)),
            min(6, len(parts)) / 6,
            bool(u.query),
            name.endswith((".gov", ".gov.uk", ".gouv.fr")),
            name.endswith((".edu", ".ac.uk")),
            name.endswith(".org"),
            name in SOCIAL,
            name in REF,
            min(1, np.log1p(n) / 5),
            (strength + 0.5 * 10) / (n + 10) - 0.5,
        ],
        dtype=float,
    )
    return z


def design(q, urls, target, auth):
    candidate = url_features(q, urls[target], auth, cold=True)
    rivals = urls[:target] + urls[target + 1 :]
    field = np.stack([url_features(q, u, auth, cold=False) for u in rivals])
    n = len(rivals)
    phase = np.arange(n + 1) / n
    diff = (field - candidate) / n
    cumulative = np.vstack((np.zeros(field.shape[1]), np.cumsum(diff, axis=0)))
    common = phase[:, None] * diff.sum(axis=0)
    first = (phase == 0).astype(float)
    last = (phase == 1).astype(float)
    top3 = np.arange(n + 1) < 3
    same = np.zeros(n + 1)
    for k in range(1, n):
        same[k] = site(rivals[k - 1]) == site(rivals[k])
    intercept = np.column_stack((phase, phase**2, first, last))
    gate = np.column_stack(
        (
            first[:, None] * candidate[[0, 1, 2, 3]],
            top3[:, None] * candidate[[0, 1, 2, 3]],
        )
    )
    return (
        np.column_stack((cumulative, intercept, gate, same)),
        np.column_stack((common, intercept, gate, np.zeros(n + 1))),
        bool(max(candidate[:2])),
    )


def fit(examples, model):
    groups = defaultdict(list)
    for x in examples:
        groups[len(x[model])].append((x[model], x[2]))
    data = [
        (np.array([x for x, y in group]), np.array([y for x, y in group]))
        for group in groups.values()
    ]

    def f(w):
        val = w.dot(w)
        grad = 2 * w.copy()
        for x, y in data:
            logits = np.einsum("nsd,d->ns", x, w)
            partition = logsumexp(logits, axis=1)
            val += np.sum(partition - logits[np.arange(len(y)), y])
            prob = np.exp(logits - partition[:, None])
            prob[np.arange(len(y)), y] -= 1
            grad += np.einsum("ns,nsd->d", prob, x)
        return val, grad

    out = minimize(
        f,
        np.zeros(data[0][0].shape[-1]),
        jac=True,
        method="L-BFGS-B",
        options={"maxiter": 500, "ftol": 1e-12, "gtol": 1e-5},
    )
    if not out.success:
        raise RuntimeError(out.message)
    return out.x


def metrics(pred, med, truth, width):
    n = len(truth)
    if not n:
        return {"n": 0}
    delta = abs(pred - truth)
    calls = pred < width - 1
    real = truth < width - 1

    def rate(a):
        return float(np.mean(a)) if len(a) else None

    return dict(
        n=n,
        exact=rate(pred == truth),
        mae_map=rate(delta),
        mae_median=rate(abs(med - truth)),
        side_of_incumbent=rate(1 - delta / (width - 1)),
        rank_one_precision=rate((truth == 0)[pred == 0]),
        rank_one_recall=rate((pred == 0)[truth == 0]),
        rank_one_calls=int(sum(pred == 0)),
        rank_one_truth=int(sum(truth == 0)),
        named_next_calls=int(sum(calls)),
        named_next_precision=rate((pred == truth)[calls]),
        named_next_recall=rate((pred == truth)[real]),
        append_calls=int(sum(~calls)),
        append_truth=int(sum(~real)),
        append_precision=rate((pred == truth)[~calls]),
        append_recall=rate((pred == truth)[~real]),
    )


def interval(a, groups):
    unique, ix = np.unique(groups, return_inverse=True)
    num = np.bincount(ix, weights=a)
    den = np.bincount(ix)
    rng = np.random.default_rng(814)
    draws = []
    for _ in range(2000):
        selected = rng.integers(0, len(unique), len(unique))
        draws.append(num[selected].sum() / den[selected].sum())
    return np.quantile(draws, [0.025, 0.975]).tolist()


def run(path, width):
    boards, attrition = load(path, width)
    train, test = {}, {}
    for q, urls in boards.items():
        if hashint("split|" + q) % 10 < 3:
            test[q] = urls
        else:
            remaining = [u for u in urls if not held_site(site(u))]
            if len(remaining) >= max(3, width // 2):
                train[q] = remaining
    assert not set(train) & set(test)
    assert all(not held_site(site(u)) for urls in train.values() for u in urls)
    folds = {q: hashint("fold|" + q) % 3 for q in train}
    priors = [
        prior({q: urls for q, urls in train.items() if folds[q] != f}) for f in range(3)
    ]
    all_prior = prior(train)

    def examples(data, testing):
        ex = []
        for q, urls in data.items():
            counts = Counter(map(site, urls))
            for y, u in enumerate(urls):
                s = site(u)
                if counts[s] != 1 or testing != held_site(s):
                    continue
                x0, x1, brand = design(
                    q, urls, y, all_prior if testing else priors[folds[q]]
                )
                rivals = urls[:y] + urls[y + 1 :]
                ex.append((x0, x1, y, q, s, brand, u, rivals))
        return ex

    training = examples(train, False)
    testing = examples(test, True)
    info = dict(
        width=width,
        attrition=attrition,
        train_queries=len(train),
        train_examples=len(training),
        held_queries=len(test),
        held_eligible_queries=len(set(x[3] for x in testing)),
        held_examples=len(testing),
        held_unique_sites=len(set(x[4] for x in testing)),
    )
    if not training or not testing:
        return info, []
    weights = [fit(training, i) for i in (0, 1)]
    prob = []
    for i, w in enumerate(weights):
        logits = np.einsum("nsd,d->ns", np.stack([x[i] for x in testing]), w)
        prob.append(np.exp(logits - logsumexp(logits, axis=1)[:, None]))
    truth = np.array([x[2] for x in testing])
    train_bins = np.array(
        [int(np.floor(0.5 + (width - 1) * x[2] / (len(x[0]) - 1))) for x in training]
    )
    centered = (width - 1) // 2
    mode = int(np.argmax(np.bincount(train_bins, minlength=width)))
    median = int(np.median(train_bins))
    hindsight = int(np.argmax(np.bincount(truth, minlength=width)))
    methods = {
        k: (np.full(len(truth), v), np.full(len(truth), v))
        for k, v in (
            ("midpoint", centered),
            ("train_mode", mode),
            ("train_median", median),
            ("hindsight_mode", hindsight),
        )
    }
    for name, p in zip(["slate", "unordered"], prob):
        methods[name] = (
            np.argmax(p, axis=1),
            np.argmax(np.cumsum(p, axis=1) >= 0.5, axis=1),
        )
    info["constant_slots_1_based"] = {
        "midpoint": centered + 1,
        "train_mode": mode + 1,
        "train_median": median + 1,
        "hindsight_mode": hindsight + 1,
    }
    info["rank_counts_train_normalized"] = np.bincount(
        train_bins, minlength=width
    ).tolist()
    info["rank_counts_test"] = np.bincount(truth, minlength=width).tolist()
    info["metrics"] = {k: metrics(a, b, truth, width) for k, (a, b) in methods.items()}
    conf = prob[0].max(axis=1)
    masks = {str(v): conf >= v for v in (0.30, 0.50, 0.90)}
    brands = np.array([x[5] for x in testing], dtype=bool)
    masks["brand_url_match"] = brands
    masks["other"] = ~brands
    sites = np.array([x[4] for x in testing])
    queries = np.array([x[3] for x in testing])
    info["selective"] = {}
    for name, mask in masks.items():
        subset = {
            k: metrics(a[mask], b[mask], truth[mask], width)
            for k, (a, b) in methods.items()
        }
        subset["coverage"] = float(mask.mean())
        subset["sites"] = len(set(sites[mask]))
        subset["queries"] = len(set(queries[mask]))
        info["selective"][name] = subset
    info["top_site_counts"] = Counter(sites).most_common(10)
    m = methods["slate"]
    info["pairwise_differences"] = {}
    for k, v in methods.items():
        if k == "slate":
            continue
        pairs = {
            "exact_gain": (m[0] == truth).astype(float) - (v[0] == truth),
            "median_mae_reduction": abs(v[1] - truth) - abs(m[1] - truth),
        }
        info["pairwise_differences"][k] = {
            label: {
                "mean": float(s.mean()),
                "query95": interval(s, queries),
                "site95": interval(s, sites),
            }
            for label, s in pairs.items()
        }
    records = []
    for i, x in enumerate(testing):
        pred = int(m[0][i])
        y = int(truth[i])
        records.append(
            dict(
                query_family=x[3],
                target_site=x[4],
                target_url=x[6],
                actual_slot=y + 1,
                predicted_slot=pred + 1,
                posterior_median=int(m[1][i]) + 1,
                max_score=float(conf[i]),
                predicted_next=x[7][pred] if pred < len(x[7]) else None,
                actual_next=x[7][y] if y < len(x[7]) else None,
            )
        )
    return info, records


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", type=Path, default=BASE / "benchmark_dataset_links.zip")
    ap.add_argument("--out", type=Path, default=BASE)
    options = ap.parse_args()
    if hashlib.sha256(options.zip.read_bytes()).hexdigest() != ZIP_HASH:
        raise ValueError("Input archive digest disagrees")
    results = {}
    for width in (10, 5):
        info, records = run(options.zip, width)
        results[str(width)] = info
        if records:
            with (options.out / f"predictions_{width}.csv").open("w") as out:
                writer = csv.DictWriter(out, records[0])
                writer.writeheader()
                writer.writerows(records)
        if (
            width == 10
            and info["held_examples"] >= 100
            and info["held_eligible_queries"] >= 25
        ):
            break
    (options.out / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    print(
        json.dumps(
            {
                k: {
                    j: i[j]
                    for j in (
                        "attrition",
                        "train_examples",
                        "held_examples",
                        "held_eligible_queries",
                        "held_unique_sites",
                    )
                }
                for k, i in results.items()
            }
        )
    )
