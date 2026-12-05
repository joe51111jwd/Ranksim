"""Compare the submitted site's content with observed organic results before indexing.

All observed positions are preserved. The insertion range conditions on the
observed field and orders only page content. The site's history, rank labels,
and any other Google ranking features are excluded from the page-content scorer.
A separate comparison uses only titles and descriptions from each side. The
local domain reference is evaluated on entrants withheld from the fit.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace

import numpy as np

from bs4 import BeautifulSoup

from aeo.config import Settings
from aeo.crawl.extract import extract_html
from aeo.crawl.urls import domain_of, normalize_url
from aeo.ranksim.features import PageDoc
from aeo.ranksim.forecast.content import (
    MODE_CROSS,
    MODELS_MANIFEST,
    ContentScorer,
    PageText,
    page_text_from_fields,
)
from aeo.ranksim.project import Project, _pull_order, _read_json, _variants, latest_google
from aeo.ranksim.relevance import TopicModel, readable
from aeo.ranksim.site_history import RealList, SiteIndex, fit_site_history, site_history_position, site_key
from aeo.ranksim.store import RsPage, open_session
from aeo.ranksim.workspace import load_meta, role_of

LIMITATION = (
    "PREDICTED slots compare page content against the captured organic field. The site can also remain "
    "unindexed or rank below the captured results. Ties, missing pages and gaps widen the conditional "
    "slot range. Its bounds do not measure forecast error or the chance of ranking. The stored page copy "
    "may come from a different date than its observed result."
)


@dataclass
class _Page:
    doc: PageDoc
    text: PageText
    exclusion: str = ""
    source: str = ""
    stored_at: str | None = None


def _parsed(url: str, html: str, *, submitted: bool = False) -> _Page:
    data = extract_html(html, url)
    doc = PageDoc(url=url, title=data.title, h1=data.h1, body=data.main_text,
                  headings=" ".join(str(h["text"]) for h in data.headings), word_count=data.word_count)
    text = page_text_from_fields(title=data.title, h1=data.h1, meta_description=data.meta_description,
                                 body=data.main_text, url=url)
    exclusion = ""
    if submitted:
        head = BeautifulSoup(html, "lxml")
        for tag in head.find_all("meta"):
            if str(tag.get("name", "")).strip().lower() in {"robots", "googlebot"}:
                directives = re.split(r"[\s,;]+", str(tag.get("content", "")).strip().lower())
                if {"noindex", "none"}.intersection(directives):
                    exclusion = "Page declares noindex."
                    break
        if not exclusion and data.canonical:
            try:
                canonical_matches = normalize_url(data.canonical) == normalize_url(url)
            except ValueError:
                canonical_matches = False
            if not canonical_matches:
                exclusion = "Page declares a different canonical URL."
        if not exclusion and not readable(doc):
            exclusion = "Too little readable text for the on-topic check."
    return _Page(doc, text, exclusion)


def score_contents(scorer: ContentScorer, query: str, inputs: list[PageText]) -> list[float | None]:
    """One common model/scale for every page. Only page-native inputs are supported."""
    if scorer.mode == MODE_CROSS:
        inputs = [replace(page, body_passages=()) for page in inputs]
    return [result.value for result in scorer.score_many([(query, page) for page in inputs])]


def _stored_pages(project: Project, snapshot, wanted: set[str], database: str) -> dict[str, _Page]:
    """Fetch only the needed page records, once per run, without fitting a ranker."""
    if not wanted:
        return {}
    variants = sorted({variant for url in wanted for variant in _variants(url)})
    stored = {}
    with open_session(database) as session:
        for start in range(0, len(variants), 400):
            rows = session.query(RsPage.url, RsPage.raw_html, RsPage.fetched_at).filter(
                RsPage.url.in_(variants[start:start + 400]), RsPage.status == "fetched"
            ).order_by(RsPage.fetched_at, RsPage.url).yield_per(20)
            for url, html, stamp in rows:
                if html and html.strip():
                    page = _parsed(url, html)
                    page.source = "stored HTML"
                    page.stored_at = stamp.isoformat() if stamp else None
                    stored[normalize_url(url)] = page
    # A fresh import has an organic field but might not have a built engine.
    # Reuse the newest available prior extraction for each still-missing URL.
    missing = {normalize_url(url) for url in wanted} - stored.keys()
    if not missing:
        return stored
    pulls = project.dir / "pulls"
    snapshot_order = _pull_order(pulls / snapshot.pull_id)
    directories = sorted((folder for folder in pulls.iterdir() if folder.is_dir()
                          and _pull_order(folder) <= snapshot_order), key=_pull_order, reverse=True)
    for folder in directories:
        saved = folder / "engine" / "pages.json"
        if not saved.is_file():
            continue
        payload = _read_json(saved)
        if payload is None:
            continue
        dates = payload.get("stored_at", {})
        for row in payload.get("pages", []):
            key = normalize_url(row["url"])
            if key not in missing or row.get("content_missing"):
                continue
            doc = PageDoc(**{field: row[field] for field in ("url", "title", "h1", "body", "headings", "word_count")
                             if field in row})
            if doc.body or doc.title or doc.h1:
                text = page_text_from_fields(title=doc.title, h1=doc.h1, meta_description=None, body=doc.body, url=doc.url)
                stored[key] = _Page(doc, text, source=f"saved page extraction from pull {folder.name}",
                                    stored_at=dates.get(key))
                missing.remove(key)
        if not missing:
            break
    return stored


def _comparison(value: float | None, own: float) -> str:
    if value is None:
        return "unknown"
    if math.isclose(value, own, rel_tol=1e-6, abs_tol=1e-8):
        return "tie"
    return "ahead" if value > own else "behind"


def _snippet_board(query, eligible, observed, scorer):
    """Use the same two text fields on each side. This never supplies missing page scores."""
    external = {}
    for row in observed:
        if row["role"] != "you":
            key = normalize_url(row["url"])
            # Multiple result rows can name the same URL. Keep its first usable snippet.
            if key not in external or not any(external[key]):
                external[key] = (row["title"], row["snippet"])
    if not eligible or not any(any(pair) for pair in external.values()):
        return None
    pairs = [(p.text.title, p.text.meta_description) for p in eligible] + list(external.values())
    values = [s.value for s in scorer.score_snippets([(query, title, desc) for title, desc in pairs])]
    choices = [(value, p) for value, p in zip(values, eligible) if value is not None]
    scores = dict(zip(external, values[len(eligible):]))
    for row in observed:
        if row["role"] != "you":
            row["snippet_score"] = scores[normalize_url(row["url"])]
    if not choices or not any(value is not None for value in scores.values()):
        return None
    best = max(value for value, _ in choices)
    tied = [p for value, p in sorted(choices, key=lambda pair: (-pair[0], pair[1].doc.url))
            if _comparison(value, best) == "tie"]
    matches = {key: _comparison(value, best) for key, value in scores.items()}
    for row in observed:
        if row["role"] != "you":
            row["snippet_comparison"] = matches[normalize_url(row["url"])]
    low = 1 + sum(v == "ahead" for v in matches.values())
    high = low + sum(v == "tie" for v in matches.values())
    missing = sum(v == "unknown" for v in matches.values())
    return {
        "url": tied[0].doc.url, "title": tied[0].doc.title, "description": tied[0].text.meta_description,
        "alternative_urls": [p.doc.url for p in tied[1:]],
        "score": best, "scored_count": len(matches) - missing, "missing_count": missing,
        "slot_low": low, "slot_high": high, "method": scorer.model_name,
        "note": "Text match among scored titles and descriptions only. Google can rewrite a result's displayed "
                "title and snippet for each search. This comparison estimates neither a Google rank nor entry odds.",
    }


def _query_board(project, meta, query, entry, submitted, stored, scorer):
    from aeo.ranksim.preindex_serp import surface_for_search

    rows = sorted(entry.results, key=lambda r: r.position) if entry else []
    observed = []
    external = {}
    for row in rows:
        role = role_of(project, meta, row.url)
        key = normalize_url(row.url)
        page = stored.get(key)
        observed.append({
            "position": row.position, "url": row.url, "domain": domain_of(row.url), "title": row.title,
            "snippet": row.snippet, "role": role, "stored": None if role == "you" else page is not None,
            "content_source": page.source if page else None, "stored_at": page.stored_at if page else None,
            "comparison": "own" if role == "you" else "unknown", "content_score": None,
            "snippet_comparison": "own" if role == "you" else "unknown", "snippet_score": None,
        })
        if role != "you":
            external.setdefault(key, page)

    rivals = []
    for domain in meta.competitors:
        listed = next((r for r in observed if r["domain"] == domain or r["domain"].endswith("." + domain)), None)
        rivals.append({"domain": domain, "observed_position": listed["position"] if listed else None,
                       "observed_url": listed["url"] if listed else None})
    site_position = next((r["position"] for r in observed if r["role"] == "you"), None)
    depth = max((r["position"] for r in observed if r["role"] != "you"), default=0)
    filled_slots = {r["position"] for r in observed if 1 <= r["position"] <= depth}
    gaps = depth - len(filled_slots)
    surface = surface_for_search(entry)
    board = {
        "query": query, "status": "insufficient_data", "reason": "", "confidence": "UNSURE",
        "source": entry.source if entry else None, "pulled_at": entry.pulled_at if entry else None,
        "surface": surface, "observed": observed, "competitors": rivals,
        "best_url": None, "best_title": None, "alternative_urls": [], "topic_status": None,
        "predicted_slot": None, "slot_low": None, "slot_high": None, "unobserved_slots": gaps,
        "observed_site_position": site_position, "observed_url_position": None,
        "candidate_count": len(external), "scored_count": 0, "missing_count": len(external),
        "page_matches": [],
    }
    # Only observable competitor content goes into the topic reference. In
    # particular, a matching URL in the submitted site's history gives no bonus.
    reference = [stored[normalize_url(r.url)].doc for r in rows if 1 <= r.position <= 10
                 and not project.is_our_url(r.url) and normalize_url(r.url) in stored]
    model = TopicModel({query: reference})
    eligible = []
    by_page = {}
    for page in submitted:
        if page.exclusion:
            match = {"url": page.doc.url, "topic_status": "ineligible", "reason": page.exclusion, "content_score": None}
        else:
            check = model.check(query, page.doc)
            # Without reference copies the gate can check query words and
            # repetition, but cannot establish agreement with an observed field.
            topic_status = check.status
            if not model.readable[query] and check.on_topic is not False:
                topic_status = "no readable reference pages"
            match = {"url": page.doc.url, "topic_status": topic_status, "reason": None, "content_score": None}
            if check.on_topic is not False and check.status != "not checked":
                eligible.append(page)
        board["page_matches"].append(match)
        by_page[page.doc.url] = match

    # Score each eligible submission and each available external URL once with
    # identical fields. Readable references can be sparse even in a full SERP.
    comparable = {url: page for url, page in external.items() if page is not None and readable(page.doc)}
    values = score_contents(scorer, query, [p.text for p in eligible] + [p.text for p in comparable.values()])
    eligible_scored = []
    for page, score in zip(eligible, values[:len(eligible)]):
        by_page[page.doc.url]["content_score"] = score
        if score is not None:
            eligible_scored.append((score, page))
    rival_scores = dict(zip(comparable, values[len(eligible):]))
    board["scored_count"] = sum(value is not None for value in rival_scores.values())
    board["missing_count"] = len(external) - board["scored_count"]
    for r in observed:
        if r["role"] != "you":
            r["content_score"] = rival_scores.get(normalize_url(r["url"]))

    board["snippet_comparison"] = _snippet_board(query, eligible, observed, scorer)

    if not eligible_scored:
        if all(page.exclusion for page in submitted):
            board.update(status="ineligible", reason="No submitted page is eligible for a content comparison.")
        elif not rows:
            board["reason"] = "No organic results were recorded for this search."
        elif any(m["topic_status"] in {"off topic", "repetitive"} for m in board["page_matches"]) and not eligible:
            board.update(status="off_topic", reason="No eligible submitted page passed the query-word and topic checks.")
        else:
            board["reason"] = "The submitted pages or query have too little scorable text."
        return board

    best = max(score for score, page in eligible_scored)
    tied = [p for score, p in sorted(eligible_scored, key=lambda pair: (-pair[0], pair[1].doc.url))
            if _comparison(score, best) == "tie"]
    selected = tied[0]
    board.update(best_url=selected.doc.url, best_title=selected.doc.title or selected.doc.h1,
                 topic_status=by_page[selected.doc.url]["topic_status"],
                 alternative_urls=[page.doc.url for page in tied[1:]])
    exact = normalize_url(selected.doc.url, keep_trailing_slash=True)
    board["observed_url_position"] = next((r["position"] for r in observed if
                                           normalize_url(r["url"], keep_trailing_slash=True) == exact), None)
    if not external or not board["scored_count"]:
        board["reason"] = "No external organic result has enough stored page content to place this submission."
        return board

    comparisons = {key: _comparison(rival_scores.get(key), best) for key in external}
    for r in observed:
        if r["role"] != "you":
            r["comparison"] = comparisons[normalize_url(r["url"])]
    low = 1 + sum(v == "ahead" for v in comparisons.values())
    high = low + gaps + sum(v in {"tie", "unknown"} for v in comparisons.values())
    outside = low > len(external) + gaps
    board.update(
        slot_low=low, slot_high=high, predicted_slot=low if low == high else None,
        status="outside" if outside else "placed",
        reason=("All captured external pages score higher on content." if outside else
                "Conditional content order among the captured external results."),
    )
    return board


def _cold_site_reference(project, entries, boards, *, synthetic):
    """Local test of the shipped site-history model on first-seen entrants.

    Three deterministic folds keep the target search out of both fitting and
    competitor presence counts, with at most three fits per board. The submitted
    registrable domain is removed everywhere. Validation targets appear on just
    one project query and only once on its list, so neither training nor the
    incumbent field contains their domain. Only the relative order among
    captured external organic positions 1..10 is tested.
    """
    validation = {
        "rows": 0, "domains": 0, "queries": 0, "mean_error": None, "midpoint_error": None,
        "mae_gain_interval": None, "accepted": False,
        "note": "Insufficient local evidence on hidden results from domains absent from the other searches.",
    }
    for board in boards:
        board["cold_site_prior"] = None
    if synthetic:
        validation["note"] = "Synthetic results cannot establish a local reference for Google placement."
        return validation

    target_domain = site_key(project.site)
    lists = []
    for q in project.searches:
        if q not in entries:
            continue
        # Require unique recorded slots and URLs; ties in observed Google
        # order do not establish the actual slot of a hidden page.
        results = sorted((r.position, r.url) for r in entries[q].results
                         if 1 <= r.position <= 10 and site_key(r.url) != target_domain)
        if (len(results) < 3 or len({pos for pos, _ in results}) != len(results)
                or len({normalize_url(url) for _, url in results}) != len(results)):
            continue
        lists.append(RealList(q, tuple(results)))
    if len(lists) < 3:
        return validation

    lists.sort(key=lambda item: hashlib.sha256(item.search.encode()).digest())
    # Presence across all target queries (even sparse lists we cannot fit on)
    # defines the hidden-domain subset, never a model feature.
    presences = defaultdict(set)
    for q in project.searches:
        if q in entries:
            for row in entries[q].results:
                if 1 <= row.position <= 10:
                    presences[site_key(row.url)].add(q)
    by_query = {b["query"]: b for b in boards}
    points = {}
    errors = []
    domains = set()
    for fold in range(3):
        train = SiteIndex([entry for i, entry in enumerate(lists) if i % 3 != fold])
        model = fit_site_history(train)
        if model is None:
            continue
        for entry in lists[fold::3]:
            urls = [url for _, url in entry.results]
            counts = Counter(site_key(url) for url in urls)
            query_errors = []
            for i, url in enumerate(urls):
                domain = site_key(url)
                if counts[domain] != 1 or len(presences[domain]) != 1:
                    continue
                slot = site_history_position(model, train, url, entry.search, urls[:i] + urls[i + 1:], band=0)
                actual = i + 1
                midpoint = (len(urls) + 1) // 2
                query_errors.append((abs(slot.position - actual), abs(midpoint - actual)))
                domains.add(domain)
            if query_errors:
                errors.append((len(query_errors), sum(e for e, _ in query_errors), sum(m for _, m in query_errors)))
            submitted = by_query[entry.search]["best_url"]
            if submitted:
                slot = site_history_position(model, train, submitted, entry.search, urls, band=0)
                points[entry.search] = {
                    "position": slot.position, "of": slot.of, "training_queries": model.n_searches,
                    "method": "site history, submitted domain withheld",
                    "note": "Conditional position among the captured top-ten competitors if this site enters the field. "
                            "This reference uses how often the competitors appear on other searches. Page edits do not "
                            "move it. The historical comparison hid pages that had already ranked.",
                }
    if not errors:
        return validation
    arr = np.asarray(errors, dtype=np.float64)
    n, model_sum, middle_sum = arr.sum(axis=0)
    validation.update(rows=int(n), domains=len(domains), queries=len(errors),
                      mean_error=float(model_sum / n), midpoint_error=float(middle_sum / n))
    # A local display guard, not a launch forecast: require replication over
    # multiple query clusters and enough independent entrants. Percentile
    # intervals resample whole queries, keeping paired competitors together.
    if len(errors) >= 5 and len(domains) >= 10:
        rng = np.random.default_rng(20261130)
        draws = []
        for _ in range(20):
            totals = arr[rng.integers(len(arr), size=(100, len(arr)))].sum(axis=1)
            draws.extend((totals[:, 2] - totals[:, 1]) / totals[:, 0])
        interval = np.quantile(draws, [0.025, 0.975]).tolist()
        validation["mae_gain_interval"] = interval
        validation["accepted"] = interval[0] > 0
        validation["note"] = ("On the historical hidden entrants this reference beat the midpoint across the "
                              "query-cluster interval." if validation["accepted"] else
                              "The local query-cluster interval does not establish a gain over the midpoint.")
    if validation["accepted"]:
        for query, point in points.items():
            by_query[query]["cold_site_prior"] = point
    return validation


def run_preindex(project: Project, pages, *, settings=None, database=None) -> dict:
    """Build a read-only board from a site submission and the project's newest snapshot."""
    from aeo.ranksim.preindex_bundle import validate_pages
    from aeo.ranksim.preindex_history import capture_histories

    submitted = [_parsed(url, html, submitted=True) for url, html in validate_pages(pages, project.site)]
    meta = load_meta(project)
    snapshot = latest_google(project)
    entries = snapshot.by_search() if snapshot is not None else {}
    observed_urls = {r.url for q in project.searches if q in entries for r in entries[q].results
                     if not project.is_our_url(r.url)}
    stored = _stored_pages(project, snapshot, observed_urls, database or (settings or Settings()).ranksim_database_url)
    # An installed wheel may omit the repository's optional model manifest.
    scorer = ContentScorer("auto" if MODELS_MANIFEST.is_file() else "lexical", allow_download=False, value_from="page")
    synthetic = meta.synthetic or any("synthetic" in (entry.source + " " + entry.provider).casefold()
                                      for entry in entries.values())
    dataset = "synthetic" if synthetic else meta.dataset
    if dataset == "none" and entries:
        dataset = "observed"
    boards = [_query_board(project, meta, q, entries.get(q), submitted, stored, scorer) for q in project.searches]
    validation = _cold_site_reference(project, entries, boards, synthetic=synthetic)
    histories = capture_histories(project, snapshot, private=dataset == "observed")
    for board in boards:
        board["capture_history"] = histories.get(board["query"])
    return {
        "project": project.slug, "site": project.site, "dataset": dataset, "dataset_label": meta.dataset_label,
        "submitted_pages": [{"url": p.doc.url, "title": p.doc.title or p.doc.h1, "word_count": p.doc.word_count,
                             "eligible": not p.exclusion, "exclusion": p.exclusion or None} for p in submitted],
        "named_domains": list(meta.competitors),
        "method": ("Pinned MiniLM-L6 page title, H1 and meta description" if scorer.mode == MODE_CROSS
                   else "Lexical BM25F over page title, H1, meta description and body"),
        "model": scorer.model_name, "backend": scorer.mode, "limitation": LIMITATION,
        "queries": boards, "site_history_validation": validation,
    }
