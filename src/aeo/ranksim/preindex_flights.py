"""Research-only target–rival ordering on flight queries, conditional on both appearing.

The experiment in evals/preindex_benchmark supplies the five training-only model
folds. This module does not estimate Google entry, absolute rank, or confidence.
It has no fitted host identifier and requires publisher text on both sides.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import unquote, urlsplit

from aeo.ranksim.forecast.content import LexicalBackend, page_text_from_fields
from aeo.ranksim.site_history import site_key

STOP = frozenset("a an the at for in of on to from with by and or is are".split())
FEATURES = (
    "page",
    "head",
    "passage",
    "title_match",
    "h1_match",
    "meta_match",
    "path_match",
    "body_match",
    "title_phrase",
    "h1_phrase",
    "title_length",
    "path_length",
    "body_length",
    "depth",
    "parameters",
    "homepage",
)


@dataclass(frozen=True)
class PublisherPage:
    url: str
    title: str
    h1: str
    meta: str
    body: str


def stable_hash(value: str) -> int:
    return int(sha256(value.strip().lower().encode("utf-8")).hexdigest()[:8], 16)


def family(url: str) -> str:
    """Fold subdomains and common country variants of a brand."""
    return site_key(url).split(".", 1)[0]


def _words(value: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", value.casefold())
    return re.findall("[a-z0-9]+", "".join(c for c in plain if not unicodedata.combining(c)))


def features(query: str, page: PublisherPage, scorer: LexicalBackend) -> list[float] | None:
    """Read only submitter-available page fields. Missing page content yields no comparison."""
    query_words = [word for word in _words(query) if word not in STOP]
    unique = set(query_words)
    url = urlsplit(page.url)
    title, h1, meta, path, body = (
        _words(value) for value in (page.title, page.h1, page.meta, unquote(url.path), page.body)
    )
    text = page_text_from_fields(
        title=page.title, h1=page.h1, meta_description=page.meta, body=page.body, url=page.url
    )
    scores = scorer.score_page(query, text)
    if not unique or scores["page"] is None:
        return None
    coverage = [
        len(unique.intersection(tokens)) / len(unique) for tokens in [title, h1, meta, path, body[:1200]]
    ]
    phrase = " " + " ".join(query_words) + " "
    phrases = [int(phrase in " " + " ".join(w for w in seq if w not in STOP) + " ") for seq in (title, h1)]
    return [
        scores["page"],
        scores["head"] or 0,
        scores["best_passage"] or 0,
        *coverage,
        *phrases,
        math.log1p(len(title)),
        math.log1p(len(path)),
        math.log1p(len(body)),
        len([part for part in url.path.split("/") if part]),
        int(bool(url.query)),
        int(not url.path.strip("/")),
    ]


def target_preference(model: dict, query: str, target: PublisherPage, rival: PublisherPage) -> float | None:
    """Return the flight ranker's uncalibrated preference in [0,1] using the target's fold.

    Values above 0.5 prefer the target. Only compare two genuinely observed
    competing results in the flight niche. Missing text and same-family pairs abstain.
    Supply the model JSON from evals/preindex_benchmark/flight_weights.json.
    """
    if model.get("schema") != "flight-pairwise-1" or list(FEATURES) != model.get("features"):
        raise ValueError("Expected the flight-pairwise-1 feature schema")
    target_family = family(target.url)
    rival_family = family(rival.url)
    if not target_family or not rival_family or target_family == rival_family:
        return None
    scorer = LexicalBackend()
    target_vector = features(query, target, scorer)
    rival_vector = features(query, rival, scorer)
    if target_vector is None or rival_vector is None:
        return None
    weights = model["folds"][str(stable_hash(target_family) % 5)]["weights"]
    logit = sum(w * (a - b) for w, a, b in zip(weights, target_vector, rival_vector, strict=True))
    if logit >= 0:
        return 1 / (1 + math.exp(-logit))
    odds = math.exp(logit)
    return odds / (1 + odds)
