"""Load saved HTML into the rank database when it is empty.

A fresh clone has no sqlite file. If saved HTML manifests exist under
data/saved_html/, load them into the rank database. This does not crawl and
does not invent pages that are not in those files.
"""

from __future__ import annotations

from pathlib import Path

from aeo.ranksim.loop import FetchResult, store_fetched_page
from aeo.ranksim.saved_html import load_saved_html
from aeo.ranksim.store import RsPage, open_session

SEED_DIR = Path("data/drafts")


def seed_corpus_if_empty(database: str, saved_dir: Path | None = None) -> str:
    session = open_session(database)
    try:
        stored = (
            session.query(RsPage)
            .filter(RsPage.status == "fetched")
            .all()
        )
        ready = sum(1 for row in stored if (row.raw_html or "").strip())
    finally:
        session.close()
    if ready:
        return f"Using {ready} pages already stored."
    saved, missing = load_saved_html(saved_dir)
    if not saved:
        note = "No saved HTML found under data/saved_html; rank database stays empty."
        if missing:
            note += f" {len(missing)} saved-HTML manifest rows had no file and were skipped."
        return note
    session = open_session(database)
    count = 0
    try:
        for url, html in saved.items():
            if not html.strip():
                continue
            store_fetched_page(session, FetchResult(url=url, html=html, status="fetched"))
            count += 1
    finally:
        session.close()
    note = f"Seeded {count} pages from {saved_dir or Path('data/saved_html')}."
    if missing:
        note += f" {len(missing)} saved-HTML manifest rows had no file and were skipped."
    return note
