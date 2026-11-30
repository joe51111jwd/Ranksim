"""Private project screens for comparing a pre-publication site with stored search results."""

from __future__ import annotations

import json

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from aeo.ranksim import workspace as ws
from aeo.ranksim.project import ProjectError, latest_google
from aeo.ranksim.serve import BUSY_TEXT, _check_csrf, _csrf_input, _not_found, _TooLarge, e, ext_link
from aeo.ranksim.workspace_ui import shell


def _page(ui, project, body: str, status: int = 200) -> HTMLResponse:
    return shell(ui, "Pre-index simulator", body, project=project, meta=ws.load_meta(project), tab="preindex", status=status)


def _form(ui, project, *, url="", html="", preview_url="", error="", imported=None) -> str:
    base = f"/p/{e(project.slug)}/preindex"
    csrf = _csrf_input(ui)
    limit = f"{ui.max_upload_bytes / (1024 * 1024):g} MiB"
    alert = f'<div class="alert alert-bad" role="alert">{e(error)}</div>' if error else ""
    notice = ""
    if imported is not None:
        notice = f'<div class="alert alert-good" role="status">Imported {e(imported)} organic results.</div>'
    capture = ""
    preview_input = ""
    source_help = ""
    if ws.load_meta(project).dataset not in {ws.DATASET_SYNTHETIC, ws.DATASET_HISTORICAL}:
        if latest_google(project) is None:
            source_help = (f'<p class="alert alert-info">This project has no saved results. Import a search below or '
                           f'<a href="/p/{e(project.slug)}">open Setup</a> to collect results for these searches.</p>')
        capture = (
            '<details class="panel"><summary class="panel-head"><strong>Import a saved search result</strong></summary>'
            f'<div class="panel-body"><form action="{base}/serp" method="post" enctype="multipart/form-data" class="form">{csrf}'
            '<div class="field"><label for="serp-json">Search provider JSON</label>'
            '<input type="file" name="capture" id="serp-json" accept=".json,application/json" required aria-describedby="serp-help">'
            '<p class="hint" id="serp-help">Accepts saved Google web results from Serper, SerpAPI or DataForSEO for your project searches.</p></div>'
            '<div class="field"><label for="capture-date">Capture date <span class="opt">(if known)</span></label>'
            '<input id="capture-date" name="captured_at" type="date"></div>'
            '<div class="form-actions"><button class="btn" type="submit">Import search result</button></div></form></div></details>'
        )
        preview_input = (
            f'<details class="mini"{" open" if preview_url else ""}><summary>Or use a public preview site</summary>'
            '<div class="field"><label for="site-preview">Preview website URL</label>'
            f'<input type="url" id="site-preview" name="preview_url" value="{e(preview_url)}" aria-describedby="preview-help">'
            '<p class="hint" id="preview-help">Reads up to 20 linked pages on the preview website. For unpublished local files, use a ZIP.</p></div></details>'
        )
    return (
        '<div class="page-head"><div><h1>Pre-index simulator</h1>'
        '<p class="sub">See which unpublished page fits each project search and how it compares with the pages already there.</p></div></div>'
        f'{alert}{notice}{source_help}<section class="panel panel-accent"><div class="panel-head"><h2>Test your website</h2></div>'
        f'<div class="panel-body"><form method="post" action="{base}" enctype="multipart/form-data" class="form" data-busy="Simulating...">{csrf}'
        '<div class="field"><label for="site-zip">Website ZIP</label>'
        '<input id="site-zip" type="file" name="website_zip" accept=".zip,application/zip" aria-describedby="site-zip-help">'
        f'<p id="site-zip-help" class="hint">Upload built HTML for {e(project.site)}. URLs come from canonical links, file paths or a manifest.csv with url,file columns. Upload limit {e(limit)}.</p></div>'
        f'<details class="mini"{" open" if url or html else ""}><summary>Or paste one page</summary>'
        '<div class="field"><label for="site-url">Intended page URL</label>'
        f'<input type="url" id="site-url" name="url" value="{e(url)}" placeholder="https://{e(project.site)}/page/"></div>'
        '<div class="field"><label for="site-html">Page HTML</label>'
        f'<textarea id="site-html" rows="6" name="html" spellcheck="false">{e(html)}</textarea></div></details>'
        f'{preview_input}'
        '<div class="form-actions"><button class="btn btn-primary" type="submit">Simulate all searches</button></div>'
        '</form></div></section>' + capture
    )


def _placement(board: dict) -> str:
    status = board["status"]
    if status == "placed":
        slot = board.get("predicted_slot")
        if slot is not None:
            return f"Conditional slot {slot}"
        if board.get("slot_low") is not None and board.get("slot_high") is not None:
            return f'Conditional slots {board["slot_low"]} to {board["slot_high"]}'
    return {
        "outside": "Below the captured field",
        "off_topic": "No matching page",
        "ineligible": "No eligible page",
        "insufficient_data": "Insufficient evidence",
    }.get(status, "Position unknown")


def _surface(board: dict) -> str:
    surface = board.get("surface") or {}
    context = surface.get("context") or {}
    labels = {
        "location": "Location", "location_name": "Location", "location_code": "Location code",
        "gl": "Country", "hl": "Language", "language_code": "Language", "device": "Device",
    }
    parameters = [
        f"{e(label)} {e(context[key])}" for key, label in labels.items() if context.get(key)
    ]
    location = '<p class="small">' + ' · '.join(parameters) + '</p>' if parameters else ""
    panels = surface.get("panels") or {}
    if not panels:
        return location + '<p class="hint">Search features were not recorded in this snapshot.</p>'
    names = {
        "ads": "Ads", "places": "Local places", "knowledgeGraph": "Knowledge panel",
        "peopleAlsoAsk": "People also ask", "answerBox": "Answer box", "relatedSearches": "Related searches",
        "topStories": "Top stories", "shopping": "Shopping", "aiOverview": "AI overview",
    }
    sections = []
    for key, content in panels.items():
        label = names.get(key, key)
        if content is None:
            body = '<p class="hint">No value supplied.</p>'
        elif content in ([], {}):
            body = '<p class="hint">Recorded empty.</p>'
        else:
            items = content if isinstance(content, list) else [content]
            entries = []
            for item in items:
                if isinstance(item, dict):
                    name = next((item.get(k) for k in ("question", "title", "name", "query", "text") if isinstance(item.get(k), str) and item[k]), "")
                    url = item.get("link") or item.get("url") or ""
                    info = item.get("snippet") or item.get("description") or item.get("answer")
                    if name or url or isinstance(info, str):
                        title = ext_link(url, name or url) if isinstance(url, str) and url else e(name)
                        detail = f'<div class="small">{e(info)}</div>' if isinstance(info, str) else ""
                        entries.append(f'<li class="break">{title}{detail}</li>')
                elif isinstance(item, str):
                    entries.append(f'<li class="break">{e(item)}</li>')
            body = '<ul class="urls">' + ''.join(entries) + '</ul>' if entries else ""
            body += '<details class="mini"><summary>Provider fields</summary>' + f'<pre class="code">{e(json.dumps(content, indent=2, ensure_ascii=False))}</pre></details>'
        sections.append(f'<details class="mini"><summary>{e(label)}</summary>{body}</details>')
    return location + '<h4>Search features in the capture</h4>' + ''.join(sections)


def _rival_summary(board: dict) -> str:
    named = [item["domain"] for item in board["competitors"]]
    domains = named or list(dict.fromkeys(row["domain"] for row in board["observed"] if row["role"] != "you"))
    if not domains:
        return ""
    comparison = "comparison"
    basis = "page content"
    if board["scored_count"] == 0 and board.get("snippet_comparison"):
        comparison = "snippet_comparison"
        basis = "titles and descriptions"
    groups = {}
    labels = {"ahead": "Above", "behind": "Below", "tie": "Tied", "unknown": "Unknown"}
    for domain in domains:
        statuses = {
            row.get(comparison, "unknown") for row in board["observed"]
            if row["role"] != "you" and (row["domain"] == domain or row["domain"].endswith("." + domain))
        }
        if not statuses:
            label = "Absent from the captured rows"
        elif len(statuses) == 1:
            label = labels.get(next(iter(statuses)), "Unknown")
        else:
            label = "Pages differ or lack evidence"
        groups.setdefault(label, []).append(domain)
    items = "".join(
        f'<li class="break"><strong>{e(label)}</strong> · {e(", ".join(groups[label]))}</li>'
        for label in ("Above", "Below", "Tied", "Pages differ or lack evidence", "Unknown", "Absent from the captured rows")
        if label in groups
    )
    heading = "Named competitors" if named else "Competing sites"
    detail = " Positions beyond the captured results are unknown." if "Absent from the captured rows" in groups else ""
    return (f'<details class="mini"{" open" if named else ""}><summary>{heading} relative to your page</summary>'
            f'<p class="hint">PREDICTED comparison using {basis}.{detail}</p><ul class="urls">{items}</ul></details>')


def _capture_history(board: dict) -> str:
    history = board.get("capture_history")
    if not history:
        return ""
    rows = []
    moved = 0
    crossed = 0
    for item in history["rows"]:
        if item["low"] is None:
            span = "Unknown"
        elif item["low"] == item["high"]:
            span = f'#{item["low"]}'
        else:
            span = f'#{item["low"]} to #{item["high"]}'
            moved += 1
        if item["seen"] and item["absent"]:
            crossed += 1
        rows.append(
            f'<tr><th scope="row" class="break">{ext_link(item["url"])}</th>'
            f'<td>{e(span)}</td><td>{e(item["seen"])}</td><td>{e(item["absent"])}</td><td>{e(item["unknown"])}</td></tr>'
        )
    dates = ", ".join(str(d) for d in history["captured_at"])
    return (
        '<details class="mini"><summary>Observed movement across repeated captures</summary>'
        f'<p><span class="tag tag-obs">REAL</span> {e(history["capture_count"])} comparable {e(history["provider"])} '
        f'captures at depth {e(history["depth"])}. {moved} {"URL" if moved == 1 else "URLs"} changed position while present. '
        f'{crossed} appeared in some captures and were absent from others.</p>'
        f'<p class="hint">{e(history["note"])}</p><p class="small break">Capture dates: {e(dates)}.</p>'
        f'<div class="table-wrap" tabindex="0" role="region" aria-label="Observed movement for {e(board["query"])}">'
        '<table class="table table-mini"><caption class="sr-only">Observed positions and coverage across repeated captures</caption>'
        '<thead><tr><th scope="col">Organic URL</th><th scope="col">Seen positions</th>'
        '<th scope="col">Present</th><th scope="col">Absent</th><th scope="col">Unknown</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div></details>'
    )


def _accuracy_note(report: dict) -> str:
    source = ("https://github.com/joe51111jwd/Ranksim/blob/a55bd9591d1f52ca60f32f6331844020a7196adf/"
              "evals/preindex_benchmark/product_results.json")
    if report.get("backend") == "lexical" and report.get("model") == "bm25f-v1":
        note = ("On 12 archived Google Custom Search flight results pages, this model scored 86 of 106 eligible "
                "rival comparisons. It earned 42 out of 86 points for ordering the pages, counting ties as half a point.")
    else:
        note = ("The archived flight replay measured the lexical model. This scoring configuration has no matching "
                "product replay on those searches.")
    return (f'<p class="small"><strong>Measured accuracy.</strong> {note} Accuracy for a newly launched site '
            f'remains unmeasured. {ext_link(source, "Product replay results")}</p>')


def _board(board: dict, index: int, synthetic: bool) -> str:
    query = e(board["query"])
    observed_label = "SYNTHETIC" if synthetic else "REAL"
    tag_class = "tag-synth" if synthetic else "tag-obs"
    rows = []
    snippet_comparison = board.get("snippet_comparison")
    raw_by_url = {
        (item.get("link") or item.get("url")): item for item in (board.get("surface") or {}).get("organic") or []
        if isinstance(item, dict) and isinstance(item.get("link") or item.get("url"), str)
    }
    comparisons = {
        "ahead": "Above your page", "behind": "Below your page", "tie": "Tied with your page",
        "unknown": "Unknown", "own": "Your existing result",
    }
    for rival in board["observed"]:
        title = rival.get("title") or rival.get("domain") or rival["url"]
        role = {"you": "Your site", "competitor": "Named competitor"}.get(rival["role"], "")
        role_chip = f' <span class="chip">{e(role)}</span>' if role else ""
        raw = raw_by_url.get(rival["url"], {})
        snippet = rival.get("snippet") or raw.get("snippet") or raw.get("description")
        summary = f'<div class="small">{e(snippet)}</div>' if isinstance(snippet, str) else ""
        extra = {k: v for k, v in raw.items() if k not in {"position", "link", "url", "title", "snippet", "description", "rank_group"}}
        if extra:
            summary += ('<details class="mini"><summary>Captured fields</summary>'
                        f'<pre class="code">{e(json.dumps(extra, indent=2, ensure_ascii=False))}</pre></details>')
        stored_label = {True: "Stored", False: "Missing", None: "Not compared"}[rival["stored"]]
        page_date = f'<div class="hint">{e(rival["stored_at"])}</div>' if rival.get("stored_at") else ""
        visible_comparison = ""
        if snippet_comparison is not None:
            visible_comparison = f'<td>{e(comparisons[rival.get("snippet_comparison", "unknown")])}</td>'
        rows.append(
            f'<tr><td class="num">#{e(rival["position"])}</td><td class="break">{ext_link(rival["url"], title)}{role_chip}'
            f'<div class="url break">{e(rival["url"])}</div>{summary}</td><td>{e(comparisons[rival["comparison"]])}</td>'
            f'{visible_comparison}<td>{stored_label}{page_date}</td></tr>'
        )
    snippet_heading = '<th scope="col">PREDICTED title and description match</th>' if snippet_comparison else ""
    observed = (
        '<div class="table-wrap" role="region" tabindex="0"'
        f' aria-label="Organic results for {query}"><table class="table preindex-board">'
        f'<caption class="sr-only">{query}. Observed results in captured order and modeled comparison with your page.</caption>'
        f'<thead><tr><th scope="col">{observed_label} slot</th><th scope="col">Organic result</th>'
        f'<th scope="col">PREDICTED page-content comparison</th>{snippet_heading}<th scope="col">Page HTML</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>' if rows else '<p>No organic rows were captured for this search.</p>'
    )
    best = ""
    if board.get("best_url"):
        best = f'<p><strong>{e(board.get("best_title") or "Selected page")}</strong><br><span class="url break">{e(board["best_url"])}</span></p>'
    snippet_summary = ""
    if snippet_comparison:
        low, high = snippet_comparison["slot_low"], snippet_comparison["slot_high"]
        placement = str(low) if low == high else f"{low} to {high}"
        snippet_summary = (
            '<section class="topic"><h3>Title and description match</h3>'
            f'<p><span class="tag tag-pred">PREDICTED</span> Match position {e(placement)} against '
            f'{e(snippet_comparison["scored_count"])} search-result excerpts. '
            f'{e(snippet_comparison["missing_count"])} missing.</p>'
            f'<p><strong>{e(snippet_comparison.get("title") or "Selected draft")}</strong><br>'
            f'<span class="url break">{e(snippet_comparison["url"])}</span></p>'
            f'<p>{e(snippet_comparison.get("description") or "")}</p>'
            f'<p class="hint">{e(snippet_comparison["note"])}</p></section>'
        )
    alternatives = board.get("alternative_urls") or []
    if alternatives:
        best += ('<details class="mini"><summary>Submitted pages tied with this choice</summary><ul class="urls">'
                 + ''.join(f'<li class="break">{e(url)}</li>' for url in alternatives) + '</ul></details>')
    prior = board.get("cold_site_prior")
    history = ""
    if prior:
        history = ('<section class="topic"><h3>New-domain reference slot</h3>'
                   f'<p><span class="tag tag-pred">PREDICTED</span> #{e(prior["position"])} of {e(prior["of"])} '
                   f'from site history across {e(prior["training_queries"])} training searches.</p>'
                   f'<p class="hint">{e(prior["note"])}</p></section>')
    site_positions = []
    if board.get("observed_site_position") is not None:
        site_positions.append(f'Best observed result for your site: #{e(board["observed_site_position"])}.')
    if board.get("observed_url_position") is not None:
        site_positions.append(f'This exact URL was observed at #{e(board["observed_url_position"])}.')
    current = f'<p class="small">{" ".join(site_positions)}</p>' if site_positions else ""
    matches = []
    for match in board.get("page_matches", []):
        assessment = match.get("reason") or match.get("topic_status") or "No assessment"
        matches.append(f'<li class="break">{e(match["url"])} · {e(assessment)}</li>')
    evaluations = ('<details class="mini"><summary>Page eligibility and topic match</summary><ul class="urls">'
                   + "".join(matches) + "</ul></details>") if matches else ""
    source = board.get("source") or "Source unrecorded"
    date = board.get("pulled_at") or "date unrecorded"
    return (
        f'<section class="panel preindex-query" id="search-{index}" aria-labelledby="search-title-{index}">'
        f'<div class="panel-head"><h2 id="search-title-{index}">{query}</h2></div><div class="panel-body">'
        f'<p><span class="tag tag-pred">PREDICTED</span> <strong>{e(_placement(board))}</strong> '
        f'<span class="chip chip-unsure">{e(board["confidence"])}</span></p>{best}<p>{e(board["reason"])}</p>'
        f'{evaluations}{snippet_summary}{history}{_rival_summary(board)}<p class="small"><span class="tag {tag_class}">{observed_label if board.get("source") else "NO CAPTURE"}</span> {e(source)} · {e(date)}</p>{current}'
        f'<p class="small">{e(board["candidate_count"])} comparison candidates · {e(board["scored_count"])} scored · '
        f'{e(board["missing_count"])} lack scorable content · {e(board.get("unobserved_slots", 0))} unobserved slots</p>{observed}{_surface(board)}{_capture_history(board)}</div></section>'
    )


def _results(report: dict, *, project_slug="", notices=()) -> str:
    queries = report["queries"]
    submitted = report["submitted_pages"]
    links = ''.join(
        f'<li><a href="#search-{i}">{e(board["query"])}</a> · {e(_placement(board))}</li>'
        for i, board in enumerate(queries, start=1)
    )
    pages = ''.join(f'<li class="break"><strong>{e(page["title"] or page["url"])}</strong> · {e(page["url"])}</li>' for page in submitted)
    again = f'<a class="btn" href="/p/{e(project_slug)}/preindex">Test another version</a>' if project_slug else ""
    calibration = report.get("site_history_validation")
    backtest = ""
    if calibration:
        measures = ""
        if calibration.get("mean_error") is not None and calibration.get("midpoint_error") is not None:
            measures = (f'Mean miss: {calibration["mean_error"]:.2f} positions for site history, '
                        f'{calibration["midpoint_error"]:.2f} for guessing the midpoint. ')
            interval = calibration.get("mae_gain_interval")
            if interval:
                measures += f'Midpoint gain interval: {interval[0]:+.2f} to {interval[1]:+.2f} positions (95% query bootstrap). '
        backtest = ('<details class="mini"><summary>Local backtest for the new-domain reference</summary>'
                    f'<p class="small">{e(calibration["rows"])} rows across {e(calibration["domains"])} domains and '
                    f'{e(calibration["queries"])} searches. {e(measures)}{e(calibration["note"])}</p></details>')
    notice = ""
    if notices:
        notice = '<section class="alert alert-warn"><h2>Preview coverage</h2><ul>' + ''.join(f"<li>{e(item)}</li>" for item in notices) + '</ul></section>'
    return (
        '<div class="page-head"><div><h1>Pre-index results</h1>'
        f'<p class="sub">Compared {len(submitted)} submitted {"page" if len(submitted) == 1 else "pages"} across {len(queries)} project {"search" if len(queries) == 1 else "searches"}.</p></div>{again}</div>{notice}'
        f'<p class="scope">{e(report["limitation"])}</p><p class="hint">Scoring method: {e(report["method"])}.</p>{_accuracy_note(report)}'
        '<section class="panel"><div class="panel-head"><h2>Results by search</h2></div><div class="panel-body">'
        f'<nav aria-label="Results by search"><ul class="urls">{links}</ul></nav>'
        f'<details class="mini"><summary>Submitted pages</summary><ul class="urls">{pages}</ul></details>{backtest}</div></section>'
        + ''.join(_board(board, i, report["dataset"] == ws.DATASET_SYNTHETIC) for i, board in enumerate(queries, start=1))
    )


def render_preindex_report(report: dict) -> str:
    """Render a portable HTML report using the same board as the private workspace."""
    from aeo.ranksim.serve import APP_CSS

    dataset = e(report.get("dataset_label") or report["dataset"])
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>Pre-index results for {e(report["site"])} | Ranksim</title><style>{APP_CSS}</style>'
        f'</head><body><main class="page"><p class="small">{e(report["site"])} · {dataset}</p>'
        + _results(report, notices=report.get("preview_notices", [])) + '</main></body></html>'
    )


def register(app: FastAPI, ui) -> None:
    from aeo.ranksim.preindex import run_preindex
    from aeo.ranksim.preindex_bundle import BundleError, read_site_preview, read_site_zip, validate_pages
    from aeo.ranksim.preindex_serp import import_serp_capture

    @app.get("/p/{slug}/preindex", response_class=HTMLResponse)
    def page(slug: str, imported: int | None = None) -> HTMLResponse:
        try:
            project = ui.project(slug)
        except LookupError:
            return _not_found(ui)
        return _page(ui, project, _form(ui, project, imported=imported))

    @app.post("/p/{slug}/preindex", response_class=HTMLResponse)
    async def simulate(slug: str, request: Request) -> HTMLResponse:
        try:
            project = ui.project(slug)
        except LookupError:
            return _not_found(ui)

        try:
            form = await request.form(max_files=1, max_fields=8, max_part_size=ui.max_upload_bytes)
        except _TooLarge:
            return _page(ui, project, _form(ui, project, error="That upload exceeds the request limit."), 413)
        except Exception:
            return _page(ui, project, _form(ui, project, error="The upload could not be read."), 400)
        try:
            _check_csrf(ui, form)
            upload = form.get("website_zip")
            has_zip = isinstance(upload, UploadFile) and bool(upload.filename)
            url, html, preview = [str(form.get(key) or "").strip() for key in ("url", "html", "preview_url")]
            values = {"url": url, "html": html, "preview_url": preview}
            if sum((has_zip, bool(url or html), bool(preview))) != 1:
                return _page(ui, project, _form(ui, project, error="Choose one website ZIP, pasted page or preview URL.", **values), 400)
            notices = []
            try:
                if has_zip:
                    data = await upload.read(ui.max_upload_bytes + 1)
                    if len(data) > ui.max_upload_bytes:
                        return _page(ui, project, _form(ui, project, error="The ZIP exceeds the upload limit."), 413)
                    pages = await run_in_threadpool(read_site_zip, data, project.site)
                elif preview:
                    if ws.load_meta(project).dataset in {ws.DATASET_SYNTHETIC, ws.DATASET_HISTORICAL}:
                        return _page(ui, project, _form(ui, project, error="Use a private project to fetch a preview site."), 403)
                    pages, notices = await run_in_threadpool(read_site_preview, preview, project.site, ui.settings)
                else:
                    if len(html.encode("utf-8")) > ui.max_upload_bytes:
                        return _page(ui, project, _form(ui, project, error="The pasted page exceeds the upload limit.", url=url), 413)
                    if not url or not html:
                        return _page(ui, project, _form(ui, project, error="Enter the intended URL and paste its HTML.", **values), 400)
                    pages = await run_in_threadpool(validate_pages, [(url, html)], project.site)
                board = await run_in_threadpool(run_preindex, project, pages, settings=ui.settings, database=ui.database)
            except (BundleError, ProjectError, ValueError) as exc:
                return _page(ui, project, _form(ui, project, error=ui.scrub(str(exc)), **values), 400)
            return _page(ui, project, _results(board, project_slug=slug, notices=notices))

        finally:
            await form.close()

    @app.post("/p/{slug}/preindex/serp")
    async def import_capture(slug: str, request: Request):
        try:
            project = ui.project(slug)
        except LookupError:
            return _not_found(ui)

        def failure(message, code=400):
            return _page(ui, project, _form(ui, project, error=message), code)

        try:
            form = await request.form(max_files=1, max_fields=4, max_part_size=ui.max_upload_bytes)
        except _TooLarge:
            return failure("The upload exceeds the request limit.", 413)
        except Exception:
            return failure("The upload could not be read.")
        try:
            _check_csrf(ui, form)
            capture = form.get("capture")
            if not isinstance(capture, UploadFile) or not capture.filename:
                return failure("Choose a saved search result JSON file.")
            data = await capture.read(ui.max_upload_bytes + 1)
            if len(data) > ui.max_upload_bytes:
                return failure("The JSON file exceeds the upload limit.", 413)
            try:
                payload = json.loads(data)
            except (ValueError, UnicodeError, RecursionError):
                return failure("The file could not be read as JSON.")
            lock = ui.jobs.project_lock(slug)
            if not lock.acquire(blocking=False):
                return failure(BUSY_TEXT, 409)
            try:
                captured = str(form.get("captured_at") or "").strip() or None
                report = await run_in_threadpool(import_serp_capture, project, payload, captured_at=captured)
                ui.forget(slug)
            except (ProjectError, ValueError) as exc:
                return failure(ui.scrub(str(exc)))
            finally:
                lock.release()
        finally:
            await form.close()
        return RedirectResponse(f"/p/{slug}/preindex?imported={report.rows}", status_code=303)
