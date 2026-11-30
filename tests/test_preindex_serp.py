import json

import httpx
import pytest

from aeo.ranksim import project as pr
from aeo.ranksim import workspace as ws
from aeo.ranksim.preindex_serp import import_serp_capture, surface_for_search
from aeo.ranksim.serp import SerperProvider


@pytest.fixture
def project(tmp_path):
    return pr.create_project("Board", "client.example", ["earthwork", "software"], root=tmp_path)


def capture(q="earthwork"):
    return {
        "searchParameters": {"q": q, "num": 10, "gl": "us", "hl": "en", "device": "mobile"},
        "organic": [
            {"position": 3, "title": "Crème — brûlée", "link": "https://client.example/a", "snippet": "A — Z", "sitelinks": []},
            {"title": "Position unavailable", "link": "https://client.example/b"},
        ],
        "peopleAlsoAsk": [{"question": "Which?", "link": "https://other.example/faq"}],
        "places": [], "knowledgeGraph": {"title": "Business"}, "futurePanel": {"count": 3},
    }


def test_surface_and_absolute_ranks_survive_import_and_reload(project):
    payload = capture()
    report = import_serp_capture(project, payload, captured_at="2026-10-01")
    assert report.rows == 1 and report.searches_missing == ["software"]
    entry = pr.latest_google(project).by_search()["earthwork"]
    assert entry.provider == "serper" and entry.source.startswith("Imported")
    assert (entry.pulled_at, entry.location, entry.language) == ("2026-10-01", "us", "en")
    assert [(r.position, r.title, r.snippet) for r in entry.results] == [(3, "Crème — brûlée", "A — Z")]
    surface = surface_for_search(entry)
    assert surface["available"] and surface["organic"] == payload["organic"]
    assert surface["context"] == payload["searchParameters"]
    assert surface["panels"] == {k: payload[k] for k in ("peopleAlsoAsk", "places", "knowledgeGraph", "futurePanel")}
    assert "ads" not in surface["panels"] and surface["panels"]["places"] == []
    assert ws.load_meta(project).dataset == ws.DATASET_OBSERVED
    assert json.loads((project.dir / "label.json").read_text())["source"] == "imported_serp"


def test_partial_import_carry_query_time_and_read_legacy_csv(project, tmp_path):
    path = tmp_path / "history.csv"
    path.write_text("query,url,position\nsoftware,https://software.example/,2\n")
    pr.import_serp_csv(project, path, "2026-09-01")
    entry = pr.latest_google(project).by_search()["software"]
    assert not surface_for_search(entry)["available"] and surface_for_search(entry)["organic"] is None
    p = capture()
    p["organic"] = []
    import_serp_capture(project, p)
    current = pr.latest_google(project).by_search()
    assert current["software"].pulled_at == "2026-09-01" and current["earthwork"].pulled_at is None
    assert surface_for_search(current["earthwork"])["organic"] == []
    assert not current["earthwork"].results
    import_serp_capture(project, {"searchParameters": {"q": "third"}, "news": []}, add_searches=True)
    current = pr.latest_google(project).by_search()
    assert current["third"].surface["organic"] is None and current["third"].surface["panels"]["news"] == []
    assert set(current) == {"earthwork", "software", "third"}


def test_archived_chunks_preserve_per_query_times_and_reject_mismatches_before_writing(project):
    item = {"query": "earthwork", "status": 200, "start": "2026-10-01T08:30:11-04:00", "raw": json.dumps(capture())}
    with pytest.raises(pr.ProjectError, match="disagree"):
        import_serp_capture(project, {"items": [item, dict(item, query="third")]}, add_searches=True)
    assert not pr.list_pulls(project) and project.searches == ["earthwork", "software"]
    import_serp_capture(project, {"source": "historical archive", "items": [item]})
    entry = pr.latest_google(project).by_search()["earthwork"]
    assert entry.pulled_at == item["start"] and entry.surface["archive"]["source"] == "historical archive"


@pytest.mark.parametrize("flag", [{"synthetic": True}, {"label": "predicted"}, {"is_google": False}, {"provider": "brave"}])
def test_import_cannot_upgrade_synthetic_predictions_or_other_engines(project, flag):
    with pytest.raises(pr.ProjectError):
        import_serp_capture(project, {**capture(), **flag})
    assert not pr.list_pulls(project)


def test_capture_blocks_demos_and_duplicate_query_contexts(project, monkeypatch):
    with pytest.raises(pr.ProjectError, match="Multiple"):
        import_serp_capture(project, [capture(), capture()])
    with pytest.raises(pr.ProjectError, match="past"):
        import_serp_capture(project, capture(), captured_at="2980-01-01")
    monkeypatch.setenv("RANKSIM_PUBLIC_DEMO", "1")
    with pytest.raises(pr.ProjectError, match="private"):
        import_serp_capture(project, capture())
    monkeypatch.delenv("RANKSIM_PUBLIC_DEMO")
    ws.save_meta(project, ws.WorkspaceMeta(dataset=ws.DATASET_SYNTHETIC))
    with pytest.raises(pr.ProjectError, match="private"):
        import_serp_capture(project, capture())
    assert not pr.list_pulls(project)


def test_live_provider_keeps_surface_from_one_request_per_search(project):
    seen = []
    def handler(request):
        params = json.loads(request.content)
        seen.append(params["q"])
        results = capture(params["q"])
        results["searchParameters"] = params
        return httpx.Response(200, json=results)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        actual = pr._pull_google(project, SerperProvider("fake-provider-key", client), {}, 10, lambda *args: None)
    assert sorted(seen) == ["earthwork", "software"]
    for e in actual:
        assert e.pulled_at and e.surface["context"]["q"] == e.search
        assert e.results[0].position == 3 and "peopleAlsoAsk" in e.surface["panels"]
        assert "fake-provider-key" not in json.dumps(e.to_dict())


def test_dataforseo_organic_group_and_absolute_panel_positions(project):
    items = [{"type": "organic", "rank_group": 2, "rank_absolute": 4, "url": "https://x.example/", "description": "body"},
             {"type": "local_pack", "rank_absolute": 1, "items": []}]
    payload = {"status_code": 20000, "tasks": [{"data": {"se": "google", "keyword": "earthwork",
                    "location_code": 2840, "device": "desktop"}, "result": [
                    {"datetime": "2026-09-15 22:13:00 +00:00", "items": items}]}]}
    import_serp_capture(project, payload)
    entry = pr.latest_google(project).by_search()["earthwork"]
    assert entry.results[0].position == 2 and entry.surface["organic"][0]["rank_absolute"] == 4
    assert entry.surface["panels"]["local_pack"] == [items[1]]
    assert entry.pulled_at == "2026-09-15T22:13:00+00:00"


def test_serpapi_metadata_and_safe_query_params(project):
    payload = {"search_parameters": {"engine": "google", "q": "earthwork", "api_key": "never-store"},
               "search_metadata": {"created_at": "2026-10-12 11:12:13 UTC", "private_file": "never-store"},
               "search_information": {"organic_results_state": "Results for exact spelling"},
               "organic_results": [{"position": 2, "link": "https://x.example/question"}],
               "related_questions": [{"question": "Which one?"}], "ads": []}
    import_serp_capture(project, payload)
    entry = pr.latest_google(project).by_search()["earthwork"]
    assert entry.surface["panels"] == {"related_questions": payload["related_questions"], "ads": []}
    assert entry.surface["context"]["search_information"] == payload["search_information"]
    assert entry.results[0].position == 2 and entry.pulled_at == "2026-10-12T11:12:13+00:00"
    assert "never-store" not in json.dumps(entry.to_dict())


def test_concurrent_disjoint_capture_imports_merge_queries_and_searches(project):
    from concurrent.futures import ThreadPoolExecutor

    def add(q):
        old_copy = pr.load_project(project.slug, root=project.root)
        return import_serp_capture(old_copy, capture(q), add_searches=True).pull_id

    with ThreadPoolExecutor(max_workers=3) as pool:
        pulls = list(pool.map(add, ["new-a", "new-b", "new-c"]))
    assert len(set(pulls)) == 3
    assert set(pr.load_project(project.slug, root=project.root).searches) == {"earthwork","software","new-a","new-b","new-c"}
    assert set(pr.latest_google(project).by_search()) == {"new-a","new-b","new-c"}


def test_live_depth_covers_only_requested_rows_but_surface_retains_all_rows():
    from aeo.ranksim.preindex_serp import live_search_results

    organic = [
        {"position": i, "link": url} for i, url in [
            (1, "https://one.example/"),
            (2, "https://one.example/?utm_source=old"),
            (3, "https://three.example/"),
            (4, "https://four.example/"),
        ]
    ]
    entry = live_search_results("serpapi", {"organic_results": organic}, {"q": "search", "num": 3}, "search", None)
    assert [r.position for r in entry.results] == [1, 3]
    assert entry.surface["organic"] == organic


def test_first_page_unlabeled_serpapi_order_is_disclosed_and_later_page_is_unknown(project):
    payload = {"search_parameters": {"q": "earthwork", "engine": "google"},
               "organic_results": [{"link": "https://one.example/"}, {"link": "https://two.example/"}]}
    import_serp_capture(project, payload)
    entry = pr.latest_google(project).by_search()["earthwork"]
    assert [r.position for r in entry.results] == [1, 2]
    assert "first-page organic list order" in entry.source
    assert entry.surface["position_basis"] == "first_page_organic_order" and entry.surface["organic"] == payload["organic_results"]
    payload["search_parameters"]["start"] = 10
    import_serp_capture(project, payload)
    later = pr.latest_google(project).by_search()["earthwork"]
    assert not later.results and later.surface["organic"] == payload["organic_results"]


def test_rich_link_credentials_removed_from_snapshot_and_labels(project):
    payload = capture()
    payload["organic"][0]["link"] = "https://site.example/page?api%5Fkey=private-value&keep=some%20words"
    payload["peopleAlsoAsk"][0]["link"] = "https://site.example/question?keep=1&Access-Token=private-value#part"
    import_serp_capture(project, payload)
    snapshot = pr.latest_google(project)
    entry = snapshot.by_search()["earthwork"]
    assert entry.results[0].url.endswith("?api%5Fkey=REDACTED&keep=some%20words")
    assert entry.surface["panels"]["peopleAlsoAsk"][0]["link"].endswith("?keep=1&Access-Token=REDACTED#part")
    assert "private-value" not in json.dumps(snapshot.to_dict())
    assert "private-value" not in (project.dir / "label.json").read_text()
