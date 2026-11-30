"""Rebuild the SmartCrew example from the archived inputs in this checkout."""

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
SLUG = "smartcrew-archive"
QUERIES = (
    "dirt work software",
    "heavy civil software",
    "best software for small dirt work contractors",
    "best excavation contractor software",
    "earthwork estimating software",
    "heavyjob alternative",
    "construction job costing software",
    "construction software pricing",
)


def replay(output: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="ranksim-preindex-") as directory:
        work = Path(directory)
        database = f"sqlite:///{work / 'ranksim.db'}"
        env = dict(os.environ, RANKSIM_DATABASE_URL=database, RANKSIM_PROJECTS_DIR=str(work / "projects"),
                   RANKSIM_MODELS_DIR=str(work / "models"), HF_HUB_OFFLINE="1")
        project_cli = [sys.executable, "-m", "aeo.ranksim", "project"]

        def run(*args: str) -> None:
            subprocess.run([*project_cli, *args], cwd=ROOT, env=env, check=True)

        run("create", "SmartCrew pre-index review", "--slug", SLUG, "--site", "www.smartcrewhq.com",
            "--searches", ";".join(QUERIES), "--max-site-pages", "0")
        project = load_project(SLUG, root=work / "projects")
        meta = load_meta(project)
        meta.competitors = ["hcss.com", "getonecrew.com", "procore.com"]
        save_meta(project, meta)

        # The publication time of each draft is unknown. Only archived rival
        # HTML is used as comparison content, never the submitted site's copies.
        with open_session(database) as session:
            archived, _missing = load_saved_html(ROOT / "smartcrew/saved_html")
            for url, html in archived.items():
                if not project.is_our_url(url):
                    store_fetched_page(session, FetchResult(url, html, "fetched", method="repository_archive"))

        captures = []
        for path in sorted((ROOT / "evals/claude/serp/2026-11-19/pull-a").glob("*.json.gz")):
            envelope = json.loads(gzip.decompress(path.read_bytes()))
            records = [item for item in envelope["items"] if item["query"] in QUERIES]
            if records:
                captures.append({**envelope, "items": records})
        if sorted(x["query"] for group in captures for x in group["items"]) != sorted(QUERIES):
            raise ValueError("Each example query needs exactly one archived Google response.")
        captured = work / "google.json"
        captured.write_text(json.dumps(captures), encoding="utf-8")
        run("import-capture", SLUG, str(captured))

        bundle = ROOT / "smartcrew/pr8_v3"
        with (bundle / "manifest.csv").open(encoding="utf-8", newline="") as handle:
            files = ["manifest.csv", *(row["file"] for row in csv.DictReader(handle))]
        website = work / "SmartCrew-PR8-v3.zip"
        with ZipFile(website, "w") as archive:
            for name in sorted(files):
                info = ZipInfo(name, (2026, 10, 29, 21, 26, 50))
                info.compress_type = ZIP_DEFLATED
                archive.writestr(info, (bundle / name).read_bytes())
        run("preindex", SLUG, str(website), "--html-out", str(output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="Path for the standalone HTML report.")
    replay(parser.parse_args().report.resolve())
