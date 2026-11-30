"""Offline pre-index comparisons carry observed evidence and never backfill Google ranks."""

import json

import pytest

from aeo.ranksim import preindex
from aeo.ranksim.forecast.content import ContentScorer
from aeo.ranksim.loop import FetchResult, store_fetched_page
from aeo.ranksim.project import create_project, import_serp_csv
from aeo.ranksim.store import open_session
from aeo.ranksim.workspace import WorkspaceMeta, save_meta

SITE = "studio.example"
KILN = "porcelain kiln"
PAINT = "watercolor brushes"
BLANK = "unobserved query"
PAGE = "https://studio.example/kiln/"
OTHER = "https://studio.example/brushes/"
RIVAL = "https://rival.example/kiln"
TIED = "https://other.example/guide"
MISSING = "https://rival.example/uncrawled"
BODY = (
    "Read the instructions carefully before choosing equipment. The workshop guide describes available sizes, "
    "typical materials, maintenance, prices, local suppliers and delivery times. Each section includes examples "
    "from an independent studio and a short checklist for a first purchase. Experienced instructors contributed "
    "notes from their teaching and practice."
)


def html(title, extra=""):
    return f"<html><head><title>{title}</title>{extra}</head><body><h1>{title}</h1><p>{BODY}</p></body></html>"


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    def local_only(backend, *, allow_download, value_from):
        assert allow_download is False
        return ContentScorer("lexical", allow_download=False, value_from=value_from)

    monkeypatch.setattr(preindex, "ContentScorer", local_only)
    project = create_project("Studio", SITE, [KILN, PAINT, BLANK], root=tmp_path / "projects")
    save_meta(project, WorkspaceMeta(dataset="historical", dataset_label="Recorded sample",
                                     competitors=["rival.example", "unlisted.example"]))
    database = f"sqlite:///{tmp_path / 'corpus.db'}"

    def fill(rows, copies):
        csv = tmp_path / "queries.csv"
        csv.write_text("query,url,position\n" + "".join(f"{q},{url},{pos}\n" for q, url, pos in rows))
        import_serp_csv(project, csv, "2020-11-01", "Saved fixture")
        with open_session(database) as session:
            for url, source in copies.items():
                store_fetched_page(session, FetchResult(url=url, html=source, status="fetched"))
        return project, database

    return project, database, fill


def test_multi_page_board_keeps_all_rows_and_accounts_for_unknowns(workspace):
    project, database, fill = workspace
    fill([(KILN, RIVAL, 1), (KILN, PAGE, 2), (KILN, TIED, 3), (KILN, MISSING, 6),
          (PAINT, RIVAL, 1)], {RIVAL: html(PAINT), TIED: html(KILN), PAGE: html("Old unrelated content")})
    result = preindex.run_preindex(project, [(OTHER, html(PAINT)), (PAGE, html(KILN))], database=database)
    json.dumps(result, allow_nan=False)
    kiln, brushes, blank = result["queries"]
    assert result["dataset"] == "historical" and result["backend"] == "lexical"
    assert [r["position"] for r in kiln["observed"]] == [1, 2, 3, 6]
    assert [r["comparison"] for r in kiln["observed"]] == ["behind", "own", "tie", "unknown"]
    assert kiln["observed"][1]["content_score"] is None
    assert kiln["source"] == "Saved fixture" and kiln["pulled_at"] == "2020-11-01"
    assert (kiln["candidate_count"], kiln["scored_count"], kiln["missing_count"], kiln["unobserved_slots"]) == (3, 2, 1, 2)
    assert (kiln["slot_low"], kiln["slot_high"], kiln["predicted_slot"]) == (1, 5, None)
    assert kiln["best_url"].rstrip("/") == PAGE.rstrip("/") and brushes["best_url"].rstrip("/") == OTHER.rstrip("/")
    assert kiln["observed_site_position"] == 2
    assert [r["observed_position"] for r in kiln["competitors"]] == [1, None]
    assert not kiln["surface"]["available"]
    assert blank["status"] == "insufficient_data" and blank["slot_low"] is None


def test_same_domain_and_exact_url_are_distinct_and_do_not_enter_scores(workspace):
    project, database, fill = workspace
    copies = {RIVAL: html("An unrelated guide"), TIED: html("Another art class")}
    fill([(KILN, RIVAL, 1), (KILN, TIED, 2)], copies)
    first = preindex.run_preindex(project, [(PAGE, html(KILN))], database=database)["queries"][0]
    fill([(KILN, RIVAL, 1), (KILN, TIED, 2), (KILN, OTHER, 7)], {OTHER: html(KILN)})
    second = preindex.run_preindex(project, [(PAGE, html(KILN))], database=database)["queries"][0]
    assert first["predicted_slot"] == second["predicted_slot"] == 1
    assert second["observed_site_position"] == 7 and second["observed_url_position"] is None
    assert second["observed"][-1]["comparison"] == "own" and second["scored_count"] == 2


def test_excluded_pages_noindex_unreadable_and_conflicting_canonical(workspace):
    project, database, fill = workspace
    fill([(KILN, RIVAL, 1)], {RIVAL: html(KILN)})
    result = preindex.run_preindex(project, [
        (PAGE, html(KILN, '<meta name="googlebot" content="follow,noindex">')),
        (OTHER, html(KILN, '<link rel="canonical" href="/different/">')),
        ("https://studio.example/shell", "<h1>Loading</h1>"),
    ], database=database)
    assert not any(p["eligible"] for p in result["submitted_pages"])
    assert all(r["status"] == "ineligible" and r["slot_low"] is None for r in result["queries"])


def test_complete_snapshot_can_place_page_outside_and_reject_off_topic(workspace):
    project, database, fill = workspace
    fill([(KILN, RIVAL, 1), (KILN, TIED, 2)], {RIVAL: html(KILN), TIED: html(KILN)})
    weak = html("Studio guide").replace(BODY, BODY + " One kiln is on display.")
    outside = preindex.run_preindex(project, [(PAGE, weak)], database=database)["queries"][0]
    assert outside["status"] == "outside" and outside["predicted_slot"] == 3
    off = preindex.run_preindex(project, [(PAGE, html(PAINT))], database=database)["queries"][0]
    assert off["status"] == "off_topic" and off["best_url"] is None


def test_tied_submissions_and_missing_competitors_reproduce_coverage(workspace):
    project, database, fill = workspace
    fill([(KILN, MISSING, 1)], {})
    pairs = [(PAGE, html(KILN)), (OTHER, html(KILN))]
    a = preindex.run_preindex(project, pairs, database=database)["queries"][0]
    b = preindex.run_preindex(project, list(reversed(pairs)), database=database)["queries"][0]
    assert a["best_url"] == b["best_url"] and a["alternative_urls"] == b["alternative_urls"]
    assert len(a["alternative_urls"]) == 1
    assert a["status"] == "insufficient_data" and a["predicted_slot"] is None
    assert a["observed"][0]["stored"] is False and a["missing_count"] == 1


def test_can_run_before_first_pull(workspace):
    project, database, _ = workspace
    result = preindex.run_preindex(project, [(PAGE, html(KILN))], database=database)
    assert len(result["queries"]) == len(project.searches)
    assert all(row["status"] == "insufficient_data" and row["source"] is None for row in result["queries"])


def test_uncrawled_raw_capture_supports_separate_text_comparison(workspace):
    from aeo.ranksim.preindex_serp import import_serp_capture

    project, database, _ = workspace
    save_meta(project, WorkspaceMeta(dataset="observed", competitors=["rival.example"]))
    payload = {
        "provider": "serper", "searchParameters": {"q": KILN, "gl": "us", "hl": "en"},
        "organic": [{"position": 1, "link": RIVAL, "title": "Other tools", "snippet": "Studio supplies"},
                    {"position": 2, "link": TIED, "title": KILN},
                    {"position": 3, "link": MISSING}],
    }
    import_serp_capture(project, payload, captured_at="2020-11-01")
    result = preindex.run_preindex(project, [(PAGE, html(KILN))], database=database)["queries"][0]
    assert result["status"] == "insufficient_data" and result["predicted_slot"] is None
    assert result["scored_count"] == 0 and result["missing_count"] == 3
    snippet = result["snippet_comparison"]
    assert (snippet["slot_low"], snippet["slot_high"], snippet["scored_count"], snippet["missing_count"]) == (1, 2, 2, 1)
    assert [r["snippet_comparison"] for r in result["observed"]] == ["behind", "tie", "unknown"]
    assert all(r["content_score"] is None for r in result["observed"])
    assert result["surface"]["available"] and result["surface"]["context"]["gl"] == "us"


def test_cold_site_prior_is_validated_on_unseen_domains_and_held_out_searches(tmp_path, monkeypatch):
    from aeo.ranksim.project import SearchResults, SerpResult
    from aeo.ranksim.site_history import site_key

    queries = [f"studio equipment {i}" for i in range(12)]
    project = create_project("Studio", SITE, queries, root=tmp_path / "projects")
    entries = {}
    boards = []
    for i, q in enumerate(queries):
        urls = [f"https://leader{k}.example/{i}" for k in range(4)]
        urls += [f"https://entrant{i}-{k}.example/info" for k in range(2)]
        urls.append(OTHER)
        entries[q] = SearchResults(q, [SerpResult(n, url, "") for n, url in enumerate(urls, 1)],
                                   "Controlled fixture", "test", None)
        boards.append({"query": q, "best_url": PAGE})

    original = preindex.site_history_position
    def check_inputs(model, index, url, query, rivals, **kwargs):
        assert query not in index.by_search
        assert site_key(url) not in index.base
        assert site_key(SITE) not in index.base
        assert all(site_key(r) != site_key(url) for r in rivals)
        return original(model, index, url, query, rivals, **kwargs)

    monkeypatch.setattr(preindex, "site_history_position", check_inputs)
    result = preindex._cold_site_reference(project, entries, boards, synthetic=False)
    assert result["accepted"] and result["mae_gain_interval"][0] > 0
    assert result["rows"] == result["domains"] == 24 and result["queries"] == 12
    assert result["mean_error"] < result["midpoint_error"]
    assert all(b["cold_site_prior"]["of"] == 7 and b["cold_site_prior"]["training_queries"] == 8 for b in boards)
    skipped = preindex._cold_site_reference(project, entries, boards, synthetic=True)
    assert not skipped["accepted"] and all(b["cold_site_prior"] is None for b in boards)


def test_cold_site_prior_declines_weak_or_sparse_local_evidence(workspace):
    project, database, fill = workspace
    fill([(KILN, RIVAL, 1), (KILN, TIED, 2), (KILN, MISSING, 3)], {})
    report = preindex.run_preindex(project, [(PAGE, html(KILN))], database=database)
    assert report["site_history_validation"]["rows"] == 0
    assert all(b["cold_site_prior"] is None for b in report["queries"])


def test_latest_capture_reuses_newest_prior_extraction_per_matched_rival(workspace):
    from aeo.ranksim.project import latest_google

    project, database, fill = workspace
    fill([(KILN, RIVAL, 1), (KILN, TIED, 2)], {})
    current = latest_google(project).pull_id

    def saved(pull, urls, stamp):
        folder = project.dir / "pulls" / pull / "engine"
        folder.mkdir(parents=True)
        rows = [{"url": url, "title": KILN, "h1": KILN, "body": BODY, "word_count": len(BODY.split())}
                for url in urls]
        (folder / "pages.json").write_text(json.dumps({"pages": rows, "stored_at": dict.fromkeys(urls, stamp)}))

    old, recent = "20200102T100000Z-2", "20200102T100000Z-10"
    saved(old, [RIVAL, TIED], "2020-01-02T08:00:00+00:00")
    saved(recent, [RIVAL], "2020-01-02T09:15:00+00:00")
    # A newer incomplete pull than the active capture is not historical evidence.
    saved("29990101T000000Z", [RIVAL, TIED], "2999-01-01")
    board = preindex.run_preindex(project, [(PAGE, html(KILN))], database=database)["queries"][0]
    assert latest_google(project).pull_id == current
    assert board["pulled_at"] == "2020-11-01" and board["scored_count"] == 2
    first, second = board["observed"]
    assert first["content_source"].endswith(recent) and first["stored_at"] == "2020-01-02T09:15:00+00:00"
    assert second["content_source"].endswith(old) and second["stored_at"] == "2020-01-02T08:00:00+00:00"


def test_capture_history_matches_request_and_separates_absence_from_unknown(workspace):
    from aeo.ranksim.preindex_serp import import_serp_capture
    from aeo.ranksim.project import _new_pull_id, _write_json, latest_google

    project, database, _ = workspace
    save_meta(project, WorkspaceMeta(dataset="observed", competitors=["rival.example"]))

    def save(day, ranks, *, location="Austin", device="desktop", size=3):
        raw = {"searchParameters": {"q": KILN, "gl": "us", "hl": "en", "location": location,
                                    "device": device, "num": size},
               "organic": [{"position": n, "link": url} for n, url in ranks]}
        import_serp_capture(project, raw, captured_at=day)
    first = [(1, RIVAL), (2, TIED), (3, MISSING)]
    save("2020-11-01", first)
    one = preindex.run_preindex(project, [(PAGE, html(KILN))], database=database)["queries"][0]
    assert one["capture_history"] is None
    save("2020-11-02", first)  # same file, even though its supplied date changed
    save("2020-11-03", [(1, RIVAL)], location="Dallas")
    save("2020-11-04", [(2, RIVAL)], device="mobile")
    save("2020-11-05", [(1, "https://new.example/")], size=1)
    save("2020-11-06", [(1, TIED)])  # incomplete: can't conclude RIVAL or MISSING absent
    save("2020-11-07", [(1, TIED), (2, RIVAL), (3, "https://new.example/")])
    original = latest_google(project)
    carry_id = _new_pull_id(project, None)
    _write_json(project.dir / "pulls" / carry_id / "google.json",
                {**original.to_dict(), "kind": "carried", "pull_id": carry_id, "carried_from": original.pull_id})
    board = preindex.run_preindex(project, [(PAGE, html(KILN))], database=database)["queries"][0]
    h = board["capture_history"]
    assert h["capture_count"] == 3 and h["captured_at"] == ["2020-11-01", "2020-11-06", "2020-11-07"]
    rows = {r["url"]: r for r in h["rows"]}
    vanished = rows[MISSING]
    assert vanished["seen"] == vanished["absent"] == vanished["unknown"] == 1
    assert [r["status"] for r in vanished["observations"]] == ["seen", "unknown", "absent"]
    assert rows[RIVAL]["low"] == 1 and rows[RIVAL]["high"] == 2


def test_native_capture_times_keep_genuine_stability_and_response_stats_out_of_scope(workspace):
    from aeo.ranksim.preindex_serp import import_serp_capture

    project, database, _ = workspace
    save_meta(project, WorkspaceMeta(dataset="observed"))
    for day, latency in [(1, 0.25), (2, 0.50), (3, 0.50)]:
        payload = {"search_parameters": {"q": KILN, "engine": "google", "gl": "us", "hl": "en", "num": 2},
                   "search_metadata": {"created_at": f"2020-11-0{day} 12:00:00 UTC"},
                   "search_information": {"time_taken_displayed": latency},
                   "organic_results": [{"position": 1, "link": RIVAL}, {"position": 2, "link": TIED}]}
        import_serp_capture(project, payload)
    # Re-importing the same dated capture does not add a fourth observation.
    import_serp_capture(project, payload)
    result = preindex.run_preindex(project, [(PAGE, html(KILN))], database=database)["queries"][0]
    assert result["surface"]["capture_time_basis"] == "provider"
    history = result["capture_history"]
    assert history["capture_count"] == 3 and "search_information" not in history["context"]
    assert next(r for r in history["rows"] if r["url"] == RIVAL)["positions"] == [1, 1, 1]
