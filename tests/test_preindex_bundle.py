import io
import zipfile

import pytest

from aeo.config import Settings
from aeo.crawl.fetch import CrawlBatch, Fetched
from aeo.ranksim import preindex_bundle as bundle

SITE = "www.example.org"


def zipped(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return out.getvalue()


def test_zip_and_directory_use_the_same_static_paths(tmp_path):
    files = {"dist/index.html": "<title>Home</title>", "dist/about/index.htm": "About",
             "dist/pages/test.html": '<link rel="CANONICAL" href="/launch/">',
             "dist/terms & fees.html": "Fees", "__MACOSX/junk.html": "metadata", ".git/config": "hidden"}
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(content)
    pages = bundle.read_site_zip(zipped(files), SITE)
    assert pages == bundle.read_site_path(tmp_path, SITE)
    assert [url for url, _ in pages] == [
        "https://www.example.org/about/", "https://www.example.org/", "https://www.example.org/launch/",
        "https://www.example.org/terms%20%26%20fees.html",
    ]


def test_wrapped_manifest_uses_explicit_launch_order_and_skips_other_files():
    data = zipped({"export/manifest.csv": "\ufeffurl,file\r\nhttps://docs.example.org/help/,p.html\r\n",
                   "export/p.html": "Help", "export/extra.html": "Unpublished alternate"})
    assert bundle.read_site_zip(data, SITE) == [("https://docs.example.org/help/", "Help")]


@pytest.mark.parametrize("name", ["../private.html", "/etc/a.html", "a\\outside.html", "c:/drive.htm"])
def test_unsafe_archive_names_rejected(name):
    with pytest.raises(bundle.BundleError):
        bundle.read_site_zip(zipped({name: "x", "index.html": "Home"}), SITE)


@pytest.mark.parametrize("url", ["https://notexample.org/", "https://example.org.other.test/",
                                 "https://@example.org/", "file:///tmp/index.html", "https://example.org/a b"])
def test_launch_url_must_be_well_formed_and_belong_to_project(url):
    with pytest.raises(bundle.BundleError):
        bundle.validate_pages([(url, "Page")], SITE)


def test_duplicate_missing_and_empty_rejected(tmp_path):
    with pytest.raises(bundle.BundleError, match="Duplicate"):
        bundle.validate_pages([("https://example.org/one", "one"), ("http://www.example.org/one/?utm_source=z", "two")], SITE)
    with pytest.raises(bundle.BundleError, match="Missing"):
        bundle.read_site_zip(zipped({"manifest.csv": "url,file\nhttps://example.org/ok,missing.html"}), SITE)
    with pytest.raises(bundle.BundleError):
        bundle.read_site_path(tmp_path, SITE)
    with pytest.raises(bundle.BundleError):
        bundle.read_site_zip(b"not a zip", SITE)


def test_single_file_uses_caller_launch_url_and_obeys_page_limit(tmp_path, monkeypatch):
    file = tmp_path / "draft.html"
    file.write_text("Draft page")
    assert bundle.read_site_path(file, SITE, url="http://example.org/my-page") == [("http://example.org/my-page", "Draft page")]
    with pytest.raises(bundle.BundleError, match="--url"):
        bundle.read_site_path(file, SITE)
    monkeypatch.setattr(bundle, "MAX_PAGES", 1)
    with pytest.raises(bundle.BundleError, match="1 pages"):
        bundle.read_site_zip(zipped({"a.html": "a", "b.html": "b"}), SITE)


def test_zip_decompressed_page_limit_and_symlink(tmp_path, monkeypatch):
    monkeypatch.setattr(bundle, "MAX_PAGE_BYTES", 32)
    with pytest.raises(bundle.BundleError, match="exceeds"):
        bundle.read_site_zip(zipped({"index.html": "X" * 33}), SITE)
    real = tmp_path / "page.txt"
    real.write_text("private")
    (tmp_path / "index.html").symlink_to(real)
    with pytest.raises(bundle.BundleError, match="no HTML"):
        bundle.read_site_path(tmp_path, SITE)


def test_preview_preserves_launch_canonical_and_reports_skipped_pages(monkeypatch):
    base = "https://staging.example.net"
    closed = []

    class PreviewCrawler:
        def __init__(self, **settings):
            assert not settings["allow_private"]

        def close(self):
            closed.append(True)

        def crawl(self, start, *, sitemap_url, max_pages):
            assert start == base + "/"
            return CrawlBatch([
                Fetched(base, base + "/", html='<link rel="canonical" href="https://www.example.org/landing/">'),
                Fetched(base + "/b", base + "/b", html="<h1>Next</h1>", content_type="text/html"),
                Fetched(base + "/redirect", base + "/b", html="Also next"),
                Fetched(base + "/closed", base + "/closed", blocked=True, error="Blocked by robots.txt"),
                Fetched(base + "/out", "https://example.com/out", html="Other"),
            ])

    monkeypatch.setattr(bundle, "Crawler", PreviewCrawler)
    pages, notices = bundle.read_site_preview(base, SITE, Settings(crawl_allow_private=True), max_pages=5)
    assert closed and [p[0] for p in pages] == ["https://www.example.org/landing/", "https://www.example.org/b"]
    assert len(notices) == 4
    with pytest.raises(bundle.BundleError):
        bundle.read_site_preview("http://127.0.0.1", SITE, Settings())


def test_cli_import_and_preindex_no_keys_or_training(tmp_path, capsys):
    import gzip
    import json

    from aeo.ranksim.cli import main

    def command(subcommand, *args):
        main(["--database", f"sqlite:///{tmp_path}/rank.db", "project", subcommand,
              "Fixture", "--projects-dir", str(tmp_path / "projects"), *args])
        return capsys.readouterr().out

    command("create", "--site", SITE, "--searches", "boat repair")
    payload = {"searchParameters": {"q": "boat repair"}, "organic": [
        {"position": 1, "link": "https://competitor.example/boat", "title": "Boat repair", "snippet": "Repairs and service"}],
        "peopleAlsoAsk": [{"question": "How much do boat repairs cost?"}]}
    capture = tmp_path / "capture.json.gz"
    capture.write_bytes(gzip.compress(json.dumps(payload).encode()))
    command("import-capture", str(capture), "--captured-at", "2025-01-01")
    html = tmp_path / "boat.html"
    html.write_text("<h1>Boat repair</h1><title>Boat repair and service</title><p>" + "Marine boat repair. " * 15 + "</p>")
    output = tmp_path / "board.html"
    args = [str(html), "--url", "https://example.org/boat"]
    data = json.loads(command("preindex", *args, "--json", "--html-out", str(output)))
    row = data["queries"][0]
    assert row["observed"][0]["url"] == payload["organic"][0]["link"]
    assert row["surface"]["panels"]["peopleAlsoAsk"] == payload["peopleAlsoAsk"]
    assert row["slot_low"] is None
    assert payload["peopleAlsoAsk"][0]["question"] in output.read_text()
    assert "conditional slot unknown" in command("preindex", *args)
    with pytest.raises(SystemExit) as exc:
        command("import-capture", str(tmp_path / "missing.json"))
    assert exc.value.code == 2


def test_latest_capture_skips_incomplete_pull_without_loading_older_history(tmp_path, monkeypatch):
    from aeo.ranksim import project as pr

    project = pr.create_project("new", SITE, ["q"], root=tmp_path)
    for name in ["20260101T000000Z", "20260101T000000Z-9", "20260101T000000Z-10", "20260101T000000Z-11"]:
        folder = project.dir / "pulls" / name
        folder.mkdir(parents=True)
        if not name.endswith("-11"):
            pr._write_json(folder / "google.json", pr.GoogleSnapshot(name, "2026-01-01", "import", []).to_dict())
    original = pr._read_json
    accessed = []

    def read(path):
        accessed.append((path.parent.name, path.name))
        return original(path)

    monkeypatch.setattr(pr, "_read_json", read)
    assert pr.latest_google(project).pull_id.endswith("-10")
    assert accessed == [("20260101T000000Z-11", "google.json"), ("20260101T000000Z-10", "google.json")]
