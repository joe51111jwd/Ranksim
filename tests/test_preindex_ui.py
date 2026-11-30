"""Private project pre-index screens, input modes and portable reports."""

from __future__ import annotations

import io
import json
from zipfile import ZipFile

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

from aeo.config import Settings
from aeo.ranksim.project import create_project
from aeo.ranksim.serve import create_app


SITE = "myplumbing.example"
SEARCHES = ["emergency plumbing guide", "water heater repair guide"]
ARTICLE = '<h1>Emergency plumbing guide</h1>' + "<p>First check where the water is coming from and close the shutoff valve before calling a plumber. Explain whether the sink, pipes, water heater or supply line is leaking. </p>" * 5


def _client(tmp_path, *, public=False):
    settings = Settings(_env_file=None, ranksim_database_url=f"sqlite:///{tmp_path}/rank.sqlite")
    project = create_project("Plumbing", SITE, SEARCHES, root=tmp_path / "projects")
    app = create_app(settings=settings, projects_root=tmp_path / "projects", public_demo=public, csrf_token="local-token")
    return TestClient(app), f"/p/{project.slug}/preindex"


def _archive():
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("index.html", ARTICLE)
        archive.writestr("water-heater/index.html", ARTICLE.replace("Emergency plumbing", "Water heater repair"))
    return output.getvalue()


def test_nav_and_both_local_input_modes(tmp_path):
    client, route = _client(tmp_path)
    assert f'href="{route}"' in client.get(route.rsplit("/", 1)[0]).text
    assert 'aria-current="page"' in client.get(route).text
    assert client.post(route, data={"url": f"https://{SITE}/", "html": ARTICLE}).status_code == 403
    data = {"csrf": "local-token"}
    both = client.post(route, data={**data, "url": f"https://{SITE}/", "html": ARTICLE}, files={"website_zip": ("site.zip", _archive())})
    assert both.status_code == 400 and "Choose one" in both.text
    for payload in (
        {"data": {**data, "url": f"https://{SITE}/", "html": ARTICLE}},
        {"data": data, "files": {"website_zip": ("site.zip", _archive())}},
    ):
        response = client.post(route, **payload)
        assert response.status_code == 200, response.text
        doc = BeautifulSoup(response.text, "html.parser")
        assert [h.get_text(strip=True) for h in doc.select("section.preindex-query h2")] == SEARCHES
        assert all("No organic rows" in section.get_text() for section in doc.select("section.preindex-query"))
    bad = client.post(route, data=data, files={"website_zip": ("bad.zip", b"not a zip")})
    assert bad.status_code == 400


def test_observed_capture_and_features_are_rendered_as_text(tmp_path):
    client, route = _client(tmp_path)
    unsafe_title = "<script>alert('rival')</script>"
    capture = {"searchParameters": {"q": SEARCHES[0], "gl": "us", "hl": "en"},
               "organic": [{"position": 1, "link": "https://rival.example/page", "title": unsafe_title,
                            "snippet": "A captured organic description."}],
               "peopleAlsoAsk": [{"question": "When should I call a plumber?"}], "places": []}
    saved = client.post(route + "/serp", data={"csrf": "local-token", "captured_at": "2026-01-15"},
                        files={"capture": ("capture.json", json.dumps(capture))}, follow_redirects=False)
    assert saved.status_code == 303, saved.text
    assert client.get(saved.headers["location"]).status_code == 200
    result = client.post(route, data={"csrf": "local-token", "url": f"https://{SITE}/", "html": ARTICLE})
    assert result.status_code == 200, result.text
    doc = BeautifulSoup(result.text, "html.parser")
    first, second = doc.select("section.preindex-query")
    assert all(value in first.get_text() for value in [
        "2026-01-15", "REAL slot", "rival.example/page", "A captured organic description.",
        "When should I call a plumber?", "Local places", "Recorded empty.", "Country us",
    ])
    assert unsafe_title in first.get_text() and not first.select("script")
    assert "No organic rows" in second.get_text()


def test_preview_mode_uses_reported_coverage(tmp_path, monkeypatch):
    from aeo.ranksim import preindex_bundle

    def fake_preview(url, site, settings):
        assert (url, site) == ("https://stage.example/", SITE)
        return [(f"https://{SITE}/", ARTICLE)], ["Two preview pages could not be read."]

    monkeypatch.setattr(preindex_bundle, "read_site_preview", fake_preview)
    client, route = _client(tmp_path)
    result = client.post(route, data={"csrf": "local-token", "preview_url": "https://stage.example/"})
    assert result.status_code == 200 and "Two preview pages could not be read." in result.text
    synthetic = client.post("/demo/synthetic", data={"csrf": "local-token"}, follow_redirects=False)
    assert synthetic.status_code == 303
    demo_form = client.get("/p/synthetic-demo/preindex")
    assert "Use a public preview site" not in demo_form.text and 'name="preview_url"' not in demo_form.text
    refused = client.post("/p/synthetic-demo/preindex", data={"csrf": "local-token", "preview_url": "https://stage.example/"})
    assert refused.status_code == 403


def test_private_routes_hidden_in_public_demo(tmp_path):
    client, _ = _client(tmp_path, public=True)
    root = "/p/synthetic-demo"
    assert f'href="{root}/preindex"' not in client.get(root).text
    assert client.get(root + "/preindex").status_code == 404
    assert client.post(root + "/preindex", data={"csrf": "local-token"}).status_code == 404
    assert client.post(root + "/preindex/serp", data={"csrf": "local-token"}).status_code == 404


def test_portable_board_keeps_snippet_evidence_separate_from_page_placement():
    from aeo.ranksim.preindex_ui import render_preindex_report

    ours = f"https://{SITE}/guide/"
    observed = [{
        "position": i, "url": f"https://rival.example/{i}", "domain": "rival.example",
        "title": f"Rival {i}", "role": "competitor", "stored": False,
        "comparison": "unknown", "snippet_comparison": relation,
    } for i, relation in enumerate(("ahead", "behind"), 1)]
    query = {
        "query": SEARCHES[0], "status": "insufficient_data", "source": "Fixture", "pulled_at": None,
        "reason": "No stored rival content.", "confidence": "UNSURE",
        "observed": observed, "competitors": [{"domain": "rival.example", "observed_position": 1},
                                               {"domain": "missing.example", "observed_position": None}],
        "candidate_count": 2, "scored_count": 0, "missing_count": 2,
        "snippet_comparison": {"slot_low": 2, "slot_high": 2, "url": ours, "scored_count": 2,
                               "missing_count": 0, "note": "This compares visible titles and descriptions."},
    }
    report = {
        "site": SITE, "dataset": "synthetic", "method": "Lexical comparison",
        "limitation": "These are conditional comparisons.", "submitted_pages": [{"url": ours, "title": "Guide"}],
        "queries": [query],
    }
    doc = BeautifulSoup(render_preindex_report(report), "html.parser")
    assert doc.find("style") and not doc.select("link[href],script[src],a[href^='/p/']")
    board = doc.select_one(".preindex-query")
    assert all(s in board.get_text() for s in ["SYNTHETIC slot", "Insufficient evidence", "Match position 2",
                                               "missing.example", "date unrecorded", "Absent from the captured rows",
                                               "Pages differ or lack evidence", "Named competitors relative to your page"])
    assert [[c.get_text() for c in row.select("td")[2:4]] for row in board.select("tbody tr")] == [
        ["Unknown", "Above your page"], ["Unknown", "Below your page"],
    ]


def test_confidence_note_is_specific_to_the_replayed_backend():
    from aeo.ranksim.preindex_ui import _accuracy_note

    lexical = _accuracy_note({"backend": "lexical", "model": "bm25f-v1"})
    neural = _accuracy_note({"backend": "cross_encoder", "model": "a-pinned-neural-model"})
    assert "86 of 106" in lexical and "42 out of 86" in lexical and "half a point" in lexical
    assert "42 out of 86" not in neural and "no matching product replay" in neural
    assert all("newly launched site" in html and "61.33" not in html for html in (lexical, neural))


def test_repeated_capture_section_is_conditional_and_labels_missing_observations():
    from aeo.ranksim.preindex_ui import _capture_history

    assert _capture_history({"query": "q"}) == ""
    history = {
        "capture_count": 3, "provider": "serper", "depth": 10,
        "captured_at": ["2026-01-01", "2026-01-02", "2026-01-03"], "note": "Same location and language.",
        "rows": [
            {"url": "https://rival.example/a", "low": 1, "high": 3, "seen": 2, "absent": 0, "unknown": 1},
            {"url": "https://rival.example/b", "low": 8, "high": 8, "seen": 1, "absent": 2, "unknown": 0},
        ],
    }
    doc = BeautifulSoup(_capture_history({"query": "q", "capture_history": history}), "html.parser")
    assert doc.details.has_attr("open") is False
    assert "1 URL changed position" in doc.get_text()
    assert [cell.get_text() for cell in doc.select("tbody tr")[0].select("td")] == ["#1 to #3", "2", "0", "1"]
    assert [cell.get_text() for cell in doc.select("tbody tr")[1].select("td")] == ["#8", "1", "2", "0"]
    assert "REAL" in doc.get_text() and "PREDICTED" not in doc.get_text()


def test_two_matching_imports_reach_the_private_query_board(tmp_path):
    client, route = _client(tmp_path)
    params = {"q": SEARCHES[0], "gl": "us", "hl": "en", "device": "desktop", "location": "Austin", "num": 1}
    for i, day in enumerate(("2026-01-01", "2026-01-02")):
        capture = {"searchParameters": params, "organic": [{"position": 1, "link": f"https://rival.example/{i}"}]}
        imported = client.post(route + "/serp", data={"csrf": "local-token", "captured_at": day},
                               files={"capture": ("result.json", json.dumps(capture))}, follow_redirects=False)
        assert imported.status_code == 303
        ran = client.post(route, data={"csrf": "local-token", "url": f"https://{SITE}/", "html": ARTICLE})
        assert ran.status_code == 200
        doc = BeautifulSoup(ran.text, "html.parser")
        detail = doc.find("summary", string="Observed movement across repeated captures")
        if i == 0:
            assert detail is None
        else:
            text = detail.parent.get_text(" ", strip=True)
            assert "2 comparable serper captures" in text
            assert "https://rival.example/0" in text and "https://rival.example/1" in text
            assert "2026-01-01" in text and "2026-01-02" in text
