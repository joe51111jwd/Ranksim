"""Build a standalone pre-index report from a local draft bundle and archived captures."""

import argparse
import csv
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from aeo.ranksim.loop import FetchResult, store_fetched_page
from aeo.ranksim.project import load_project
from aeo.ranksim.saved_html import load_saved_html
from aeo.ranksim.store import open_session
from aeo.ranksim.workspace import load_meta, save_meta


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SLUG = "preindex-replay"
DEFAULT_QUERIES = (
    "dirt work software",
    "heavy civil software",
    "best software for small dirt work contractors",
    "best excavation contractor software",
    "earthwork estimating software",
    "heavyjob alternative",
    "construction job costing software",
    "construction software pricing",
)


def replay(
    output: Path,
    *,
    site: str,
    bundle: Path,
    captures_dir: Path,
    saved_html_dir: Path | None = None,
    queries: tuple[str, ...] = DEFAULT_QUERIES,
    competitors: list[str] | None = None,
    slug: str = DEFAULT_SLUG,
) -> None:
    with tempfile.TemporaryDirectory(prefix="ranksim-preindex-") as directory:
        work = Path(directory)
        database = f"sqlite:///{work / 'ranksim.db'}"
        env = dict(os.environ, RANKSIM_DATABASE_URL=database, RANKSIM_PROJECTS_DIR=str(work / "projects"),
                   RANKSIM_MODELS_DIR=str(work / "models"), HF_HUB_OFFLINE="1")
        project_cli = [sys.executable, "-m", "aeo.ranksim", "project"]

        def run(*args: str) -> None:
            subprocess.run([*project_cli, *args], cwd=ROOT, env=env, check=True)

        run("create", f"{site} pre-index review", "--slug", slug, "--site", site,
            "--searches", ";".join(queries), "--max-site-pages", "0")
        project = load_project(slug, root=work / "projects")
        if competitors:
            meta = load_meta(project)
            meta.competitors = list(competitors)
            save_meta(project, meta)

        # Only archived rival HTML is used as comparison content, never the submitted site's copies.
        if saved_html_dir and saved_html_dir.is_dir():
            with open_session(database) as session:
                archived, _missing = load_saved_html(saved_html_dir)
                for url, html in archived.items():
                    if not project.is_our_url(url):
                        store_fetched_page(session, FetchResult(url, html, "fetched", method="repository_archive"))

        captures = []
        for path in sorted(captures_dir.glob("*.json.gz")):
            envelope = json.loads(gzip.decompress(path.read_bytes()))
            records = [item for item in envelope["items"] if item["query"] in queries]
            if records:
                captures.append({**envelope, "items": records})
        if sorted(x["query"] for group in captures for x in group["items"]) != sorted(queries):
            raise ValueError("Each example query needs exactly one archived Google response.")
        captured = work / "google.json"
        captured.write_text(json.dumps(captures), encoding="utf-8")
        run("import-capture", slug, str(captured))

        with (bundle / "manifest.csv").open(encoding="utf-8", newline="") as handle:
            files = ["manifest.csv", *(row["file"] for row in csv.DictReader(handle))]
        website = work / "draft-bundle.zip"
        with ZipFile(website, "w") as archive:
            for name in sorted(files):
                info = ZipInfo(name, (2026, 10, 29, 21, 26, 50))
                info.compress_type = ZIP_DEFLATED
                archive.writestr(info, (bundle / name).read_bytes())
        run("preindex", slug, str(website), "--html-out", str(output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="Path for the standalone HTML report.")
    parser.add_argument("--site", required=True, help="Target site host, e.g. www.example.com")
    parser.add_argument("--bundle", type=Path, required=True, help="Directory with draft HTML files and manifest.csv")
    parser.add_argument("--captures", type=Path, default=ROOT / "evals/claude/serp/2026-11-19/pull-a")
    parser.add_argument("--saved-html", type=Path, default=None, help="Optional directory of archived rival HTML")
    parser.add_argument("--competitors", default="", help="Optional comma-separated competitor domains")
    args = parser.parse_args()
    replay(
        args.report.resolve(),
        site=args.site,
        bundle=args.bundle.resolve(),
        captures_dir=args.captures.resolve(),
        saved_html_dir=args.saved_html.resolve() if args.saved_html else None,
        competitors=[item.strip() for item in args.competitors.split(",") if item.strip()],
    )
