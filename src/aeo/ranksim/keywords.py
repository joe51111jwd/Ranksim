"""Target queries mapped to an optional sitemap snapshot.

A query is a page gap when the suggested target URL is not in the sitemap
snapshot. Both keywords.csv and sitemap_urls.txt are user-supplied under data/;
nothing is hardcoded or invented.
"""

from __future__ import annotations

import csv
import os
from dataclasses import dataclass
from pathlib import Path

from aeo.crawl.sitemap import parse_sitemap
from aeo.crawl.urls import normalize_url


def repo_root() -> Path:
    override = os.environ.get("RANKSIM_ROOT")
    if override:
        return Path(override)
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "pyproject.toml").exists():
            return parent
    return Path.cwd()


def sitemap_path() -> Path:
    return repo_root() / "data" / "sitemap_urls.txt"


def keywords_path() -> Path:
    return repo_root() / "data" / "keywords.csv"


@dataclass(frozen=True)
class Keyword:
    query: str
    intent: str
    cluster: str
    suggested_target_page: str
    page_exists: bool
    notes: str

    def as_row(self) -> dict[str, str]:
        return {
            "query": self.query,
            "intent": self.intent,
            "cluster": self.cluster,
            "suggested_target_page": self.suggested_target_page,
            "page_exists": "yes" if self.page_exists else "no",
            "notes": self.notes,
        }


def load_sitemap_urls(path: Path | None = None) -> set[str]:
    target = path or sitemap_path()
    if not target.is_file():
        return set()
    text = target.read_text(encoding="utf-8", errors="replace")
    urls: set[str] = set()
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        urls.add(normalize_url(line))
    return urls


def refresh_sitemap(text: str, path: Path | None = None) -> set[str]:
    kind, locs = parse_sitemap(text)
    if kind != "urlset":
        raise ValueError("Expected a sitemap urlset")
    urls = [normalize_url(url) for url in locs]
    target = path or sitemap_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(urls) + "\n", encoding="utf-8")
    return set(urls)


def load_keywords(
    path: Path | None = None,
    sitemap_urls: set[str] | None = None,
) -> list[Keyword]:
    """Load keywords from a CSV file and map suggested URLs against a sitemap."""
    source = path or keywords_path()
    if not source.is_file():
        return []
    known = sitemap_urls if sitemap_urls is not None else load_sitemap_urls()
    has_sitemap = sitemap_urls is not None or sitemap_path().is_file()
    rows: list[Keyword] = []
    with source.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            return []
        fields = {name.strip().lower(): name for name in reader.fieldnames}
        query_key = fields.get("query") or fields.get("keyword")
        if not query_key:
            raise ValueError(f"{source} needs a query or keyword column")
        intent_key = fields.get("intent")
        cluster_key = fields.get("cluster")
        target_key = fields.get("suggested_target_page") or fields.get("target_url") or fields.get("url")
        exists_key = fields.get("page_exists")
        notes_key = fields.get("notes")
        for raw in reader:
            query = " ".join((raw.get(query_key) or "").split())
            if not query:
                continue
            intent = (raw.get(intent_key) or "").strip() if intent_key else ""
            if not intent:
                intent = _infer_intent(query)
            cluster = (raw.get(cluster_key) or "general").strip() if cluster_key else "general"
            raw_target = (raw.get(target_key) or "").strip() if target_key else ""
            target_url = _maybe_normalize(raw_target)
            notes = (raw.get(notes_key) or "").strip() if notes_key else ""
            if target_url and has_sitemap:
                exists = target_url in known
                if not exists and not notes:
                    notes = "No matching URL in the sitemap snapshot."
            elif exists_key:
                exists = (raw.get(exists_key) or "").strip().lower() in {"yes", "true", "1"}
            else:
                exists = bool(target_url)
            rows.append(
                Keyword(
                    query=query,
                    intent=intent,
                    cluster=cluster,
                    suggested_target_page=target_url,
                    page_exists=exists,
                    notes=notes if not exists else "",
                )
            )
    return rows


def build_keywords(
    sitemap_urls: set[str] | None = None,
    keywords_file: Path | None = None,
) -> list[Keyword]:
    """Load configured keywords from CSV against the sitemap snapshot."""
    return load_keywords(path=keywords_file, sitemap_urls=sitemap_urls)


def page_gaps(rows: list[Keyword] | None = None) -> list[Keyword]:
    return [row for row in (rows if rows is not None else build_keywords()) if not row.page_exists]


def write_keywords_csv(path: Path | None = None, rows: list[Keyword] | None = None) -> Path:
    target = path or keywords_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    body = rows if rows is not None else build_keywords()
    with target.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["query", "intent", "cluster", "suggested_target_page", "page_exists", "notes"],
        )
        writer.writeheader()
        for row in body:
            writer.writerow(row.as_row())
    return target


def gap_summary(rows: list[Keyword] | None = None) -> dict[str, int]:
    body = rows if rows is not None else build_keywords()
    gaps = [row for row in body if not row.page_exists]
    return {
        "queries": len(body),
        "with_page": sum(1 for row in body if row.page_exists),
        "gaps": len(gaps),
    }


def _infer_intent(query: str) -> str:
    lowered = query.lower()
    if "alternative" in lowered or " vs " in lowered or "versus" in lowered:
        return "comparison"
    if "pricing" in lowered or "cost" in lowered or "demo" in lowered:
        return "transactional"
    return "commercial"


def _maybe_normalize(url: str) -> str:
    if not url:
        return ""
    try:
        return normalize_url(url)
    except ValueError:
        return url
