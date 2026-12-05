"""End-to-end integration tests for `ranksim web` CLI commands and `/web` FastAPI routes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aeo.config import Settings
from aeo.ranksim.cli import main as ranksim_main
from aeo.ranksim.serve import create_app


def _good_html(title: str, body_topic: str) -> str:
    body = " ".join(
        [
            f"{body_topic} expert services for Austin homeowners.",
            "Licensed technicians inspect pipes, tankless water heaters, drain lines, and pressure regulators.",
            "Every visit includes upfront flat-rate pricing, camera sewer diagnostics, emergency response,",
            "and multi-year workmanship warranties across residential and commercial properties.",
            "Customers receive detailed written estimates before any excavation or fixture replacement begins.",
        ]
        * 3
    )
    return (
        "<!doctype html><html><head>"
        f"<title>{title}</title>"
        "</head><body>"
        "<nav><a href='/'>Home</a><a href='/contact'>Contact</a></nav>"
        f"<main><h1>{title}</h1><p>{body}</p>"
        "<a href='/water-heaters'>Water Heaters</a>"
        "<a href='https://partner-trades.example/guide'>Trade Guide</a>"
        "</main></body></html>"
    )


def test_web_cli_clean_html_stats_r2_and_eval(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db_path = tmp_path / "category_web.db"
    raw_jsonl = tmp_path / "raw_pages.jsonl"
    records = [
        {
            "url": "https://austinplumb.example/drain-cleaning",
            "html": _good_html("Austin Drain Cleaning", "Drain cleaning"),
            "http_status": 200,
        },
        {
            "url": "https://blocked-site.example/page",
            "html": "<html><title>Just a moment...</title><body>cf-browser-verification</body></html>",
            "http_status": 403,
        },
        {
            "url": "https://www.smartcrewhq.com/dirtwork-software",
            "html": _good_html("SmartCrew", "Dirtwork"),
            "http_status": 200,
        },
    ]
    raw_jsonl.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        ranksim_main(
            [
                "web",
                "clean-html",
                "--input",
                str(raw_jsonl),
                "--niche",
                "plumbing",
                "--db",
                str(db_path),
                "--json",
            ]
        )
    assert exc.value.code == 0
    clean_out = json.loads(capsys.readouterr().out)
    assert clean_out["counts"]["clean"] == 1
    assert clean_out["counts"]["quarantined"] == 1
    assert clean_out["counts"]["excluded_skipped"] == 1
    assert clean_out["quarantine_breakdown"]["bot_block"] == 1

    with pytest.raises(SystemExit) as exc:
        ranksim_main(["web", "stats", "--db", str(db_path), "--json"])
    assert exc.value.code == 0
    stats_out = json.loads(capsys.readouterr().out)
    assert stats_out["clean_versions"] == 1
    assert stats_out["quarantine_counts"]["bot_block"] == 1

    with pytest.raises(SystemExit) as exc:
        ranksim_main(["web", "sync-r2", "--db", str(db_path), "--dry-run"])
    assert exc.value.code == 0
    r2_out = json.loads(capsys.readouterr().out)
    assert r2_out["dry_run"] is True

    with pytest.raises(SystemExit) as exc:
        ranksim_main(["web", "eval-edits", "--db", str(db_path), "--json"])
    assert exc.value.code == 0
    eval_out = json.loads(capsys.readouterr().out)
    assert eval_out["measured"] is False


def test_serve_registers_category_web_routes_with_strict_csp(tmp_path: Path) -> None:
    app = create_app(
        settings=Settings(),
        database=f"sqlite:///{tmp_path / 'aeo.db'}",
        projects_root=tmp_path / "projects",
        public_demo=False,
    )
    client = TestClient(app)

    home = client.get("/")
    assert home.status_code == 200
    assert 'href="/web"' in home.text

    page = client.get("/web")
    assert page.status_code == 200
    assert "script-src 'self'" in page.headers.get("content-security-policy", "")
    assert "<script>" not in page.text.lower()
    assert "<style>" not in page.text.lower()
    assert "/static/web.js" in page.text
    assert "/static/web.css" in page.text

    css = client.get("/static/web.css")
    assert css.status_code == 200
    assert "text/css" in css.headers["content-type"]

    js = client.get("/static/web.js")
    assert js.status_code == 200
    assert "javascript" in js.headers["content-type"]

    api = client.get("/api/web.json")
    assert api.status_code == 200
    payload = api.json()
    assert {"niches", "niche", "stats", "nodes", "edges", "domains", "gaps"}.issubset(payload.keys())


def test_public_demo_does_not_expose_category_web(tmp_path: Path) -> None:
    app = create_app(
        settings=Settings(),
        database=f"sqlite:///{tmp_path / 'aeo.db'}",
        projects_root=tmp_path / "projects",
        public_demo=True,
    )
    client = TestClient(app)
    assert client.get("/web").status_code == 404
    assert client.get("/api/web.json").status_code == 404


def test_web_cli_mine_edits_wires_archive_tuples_and_stores_events(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import pandas as pd
    import aeo.ranksim.archive_diff as archive_diff
    from aeo.ranksim.hygiene import clean_and_classify_html
    from aeo.ranksim.web_store import WebStore

    panel_dir = tmp_path / "panel_labs"
    panel_dir.mkdir()
    # Two clean SERP dates outside any Google core update window, with a clear +8 mover.
    df = pd.DataFrame(
        [
            {
                "niche": "plumbing",
                "search": "tankless water heater austin",
                "observed_date": "2026-01-15",
                "url": "https://austinplumb.example/tankless",
                "domain": "austinplumb.example",
                "position": 14,
            },
            {
                "niche": "plumbing",
                "search": "tankless water heater austin",
                "observed_date": "2026-02-20",
                "url": "https://austinplumb.example/tankless",
                "domain": "austinplumb.example",
                "position": 5,
            },
            {
                "niche": "plumbing",
                "search": "tankless water heater austin",
                "observed_date": "2026-01-15",
                "url": "https://steadyplumb.example/tankless",
                "domain": "steadyplumb.example",
                "position": 12,
            },
            {
                "niche": "plumbing",
                "search": "tankless water heater austin",
                "observed_date": "2026-02-20",
                "url": "https://steadyplumb.example/tankless",
                "domain": "steadyplumb.example",
                "position": 12,
            },
        ]
    )
    df.to_parquet(panel_dir / "serp.parquet", index=False)

    seen_items: list[tuple[str, str, str]] = []
    before_html = _good_html("Austin Tankless Guide", "Tankless water heater basics")
    after_html = _good_html(
        "Austin Tankless Water Heater Cost & Sizing",
        "Tankless water heater pricing, gas line sizing, and Austin permit checklist",
    )

    def _fake_batch(items, **_kwargs):
        out = []
        for url, t1, t2 in items:
            seen_items.append((url, t1, t2))
            b_clean = clean_and_classify_html(url, before_html, http_status=200)
            a_clean = clean_and_classify_html(url, after_html, http_status=200)
            out.append(
                archive_diff.ArchivePair(
                    before=archive_diff.ArchiveCapture(
                        source="common_crawl",
                        url=url,
                        timestamp="20260110000000",
                        captured_date="2026-01-10",
                        digest="before-digest",
                    ),
                    after=archive_diff.ArchiveCapture(
                        source="common_crawl",
                        url=url,
                        timestamp="20260205000000",
                        captured_date="2026-02-05",
                        digest="after-digest",
                    ),
                    before_html=before_html,
                    after_html=after_html,
                    before_clean=b_clean,
                    after_clean=a_clean,
                    no_edit=False,
                )
            )
        return out

    monkeypatch.setattr(archive_diff, "fetch_archive_pairs_batch", _fake_batch)
    db_path = tmp_path / "category_web.db"

    with pytest.raises(SystemExit) as exc:
        ranksim_main(
            [
                "web",
                "mine-edits",
                "--panel-dir",
                str(panel_dir),
                "--db",
                str(db_path),
                "--niche",
                "plumbing",
            ]
        )
    assert exc.value.code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["edit_events_stored"] >= 1
    assert len(seen_items) == payload["candidates"]
    assert all(isinstance(t, tuple) and len(t) == 3 for t in seen_items)

    store = WebStore(db_path)
    try:
        events = store.list_edit_events(niche="plumbing")
        assert len(events) >= 1
        assert any(e["source"] == "historical_cc" for e in events)
    finally:
        store.close()


def test_web_cli_sync_sweep_reads_real_scoreboard_schema(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from datetime import datetime, timedelta, timezone
    from aeo.ranksim.forecast import pipeline
    from aeo.ranksim.forecast.reader import ReplaySource
    from aeo.ranksim.forecast.scoreboard import Scoreboard
    from aeo.ranksim.forecast.types import OrganicHit, Pull, PullSpec

    sb_path = tmp_path / "scoreboard.db"
    t_pull = datetime(2026, 12, 4, 14, 0, tzinfo=timezone.utc)
    clock = pipeline.VirtualClock(t_pull)
    board = Scoreboard(f"sqlite:///{sb_path}", clock=clock.now)
    try:
        spec = PullSpec(search="drain cleaning austin", location_code=1026201, device="desktop")
        sites = ["austinplumb.example", "rivalplumb.example"]
        pulls = []
        for idx in range(5):
            at = t_pull + timedelta(minutes=2 * idx)
            stamp = at.strftime("%Y-%m-%dT%H:%M:%SZ")
            hits = tuple(
                OrganicHit(rank=r, url=f"https://{s}/drain", domain=s, site=s)
                for r, s in enumerate(sites, start=1)
            )
            pulls.append(
                Pull(
                    pull_id=f"p-drain-{idx}",
                    provider="replay",
                    endpoint="replay",
                    spec=spec,
                    requested_at=stamp,
                    completed_at=stamp,
                    ok=True,
                    status_code=20000,
                    hits=hits,
                )
            )
        pipeline.take_readings(board, ReplaySource(pulls), [spec], clock=clock)
    finally:
        board.close()

    with pytest.raises(SystemExit) as exc:
        ranksim_main(
            [
                "web",
                "sync-sweep",
                "--date",
                "2026-12-04",
                "--scoreboard",
                str(sb_path),
                "--db",
                str(tmp_path / "category_web.db"),
                "--niche",
                "plumbing",
                "--dry-run",
            ]
        )
    assert exc.value.code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] is True
    assert out["readings_found"] == 2

