"""Category Web crawler, domain archetype classifier, semantic graph, and graph features.

Builds the niche-level Category Web inside WebStore:
- Discovers real ranking domains and seed URLs from SERP panels / scoreboard DBs
  (never inventing domains, strictly excluding `EXCLUDED_SITES`).
- Classifies domain archetypes (`directory`, `forum`, `editorial`, `local_service`, `vendor`).
- Politely crawls vendor/local_service/editorial sites (robots.txt, conditional GETs,
  nested sitemaps + bounded BFS) while fetching ONLY SERP-observed seed URLs for
  directories and forums.
- Computes semantic k-NN edges (`semantic_knn`) and per-URL graph features
  (`cat_internal_pagerank`, `cat_cross_domain_inlinks`, `cat_anchor_bm25`,
  `incoming_body_anchors`, `site_focus`, `site_radius`, `category_cluster_coverage`,
  `link_depth`, `orphan`, `cannibalization_score`, `domain_archetype`).
"""

from __future__ import annotations

import asyncio
import csv
import inspect
import json
import math
import re
import sqlite3
import time
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin, urlsplit

import httpx
import numpy as np
from sklearn.cluster import KMeans
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize

from aeo.crawl.robots import crawl_delay_seconds, parse_robots
from aeo.crawl.sitemap import parse_sitemap
from aeo.crawl.urls import assert_safe_url, domain_of, normalize_url
from aeo.errors import UnsafeURL
from aeo.ranksim.forecast.config import EXCLUDED_SITES
from aeo.ranksim.site_history import site_key
from aeo.textutil import tokenize_for_search

MAX_FETCH_BYTES = 2_000_000
MAX_REDIRECTS = 5
MAX_SITEMAP_DEPTH = 4
DEFAULT_USER_AGENT = "RanksimCategoryBot/1.0"

ARCHETYPE_DIRECTORY = "directory"
ARCHETYPE_FORUM = "forum"
ARCHETYPE_EDITORIAL = "editorial"
ARCHETYPE_LOCAL_SERVICE = "local_service"
ARCHETYPE_VENDOR = "vendor"

ARCHETYPES: tuple[str, ...] = (
    ARCHETYPE_VENDOR,
    ARCHETYPE_LOCAL_SERVICE,
    ARCHETYPE_EDITORIAL,
    ARCHETYPE_DIRECTORY,
    ARCHETYPE_FORUM,
)

DIRECTORY_DOMAINS: frozenset[str] = frozenset(
    {
        "yelp.com",
        "angi.com",
        "angieslist.com",
        "thumbtack.com",
        "homeadvisor.com",
        "bbb.org",
        "yellowpages.com",
        "porch.com",
        "bark.com",
        "expertise.com",
        "g2.com",
        "capterra.com",
        "trustpilot.com",
        "mapquest.com",
        "nextdoor.com",
        "houzz.com",
        "softwareadvice.com",
        "getapp.com",
        "trustradius.com",
        "sourceforge.net",
        "manta.com",
        "superpages.com",
        "dexknows.com",
        "foursquare.com",
        "tripadvisor.com",
        "glassdoor.com",
        "indeed.com",
        "clutch.co",
        "goodfirms.co",
        "buildzoom.com",
        "networx.com",
        "improvenet.com",
        "homeguide.com",
        "fixr.com",
        "lawnstarter.com",
        "taskrabbit.com",
        "checkatrade.com",
        "birdeye.com",
        "chamberofcommerce.com",
        "merchantcircle.com",
        "alignable.com",
        "provenexpert.com",
        "peerspot.com",
        "crozdesk.com",
        "saasworthy.com",
    }
)

FORUM_DOMAINS: frozenset[str] = frozenset(
    {
        "reddit.com",
        "quora.com",
        "facebook.com",
        "youtube.com",
        "youtu.be",
        "linkedin.com",
        "tiktok.com",
        "instagram.com",
        "x.com",
        "twitter.com",
        "pinterest.com",
        "vimeo.com",
        "medium.com",
        "substack.com",
        "stackexchange.com",
        "stackoverflow.com",
        "discourse.org",
    }
)

EDITORIAL_DOMAINS: frozenset[str] = frozenset(
    {
        "wikipedia.org",
        "forbes.com",
        "thisoldhouse.com",
        "bobvila.com",
        "familyhandyman.com",
        "thespruce.com",
        "homedepot.com",
        "lowes.com",
        "consumerreports.org",
        "nerdwallet.com",
        "bankrate.com",
        "nytimes.com",
        "wsj.com",
        "washingtonpost.com",
        "usatoday.com",
        "usnews.com",
        "businessinsider.com",
        "techradar.com",
        "pcmag.com",
        "zdnet.com",
        "cnet.com",
        "wirecutter.com",
        "architecturaldigest.com",
        "bhg.com",
        "hgtv.com",
        "marthastewart.com",
        "popularmechanics.com",
        "investopedia.com",
        "wikihow.com",
        "britannica.com",
        "healthline.com",
        "webmd.com",
        "mayoclinic.org",
        "forbesadvisor.com",
        "thebalance.com",
        "fool.com",
        "smartasset.com",
    }
)

_LOCAL_SERVICE_TERMS: tuple[str, ...] = (
    "plumb",
    "hvac",
    "heating",
    "cooling",
    "roof",
    "electric",
    "landscap",
    "lawn",
    "clean",
    "pest",
    "locksmith",
    "tree",
    "fenc",
    "concrete",
    "paving",
    "asphalt",
    "remodel",
    "handyman",
    "paint",
    "dent",
    "chiro",
    "towing",
    "contractor",
    "excavat",
    "grading",
    "septic",
    "drain",
    "foundation",
    "siding",
    "gutter",
    "garage",
    "window",
    "flooring",
    "carpet",
    "moving",
    "junk",
    "restoration",
    "waterproof",
)

_SYNTHETIC_PROVIDERS: frozenset[str] = frozenset({"synthetic", "dataforseo-sandbox"})
_SITEMAP_RE = re.compile(r"(?im)^\s*sitemap:\s*(\S+)")


# ---------------------------------------------------------------------------
# Generic helpers & contract bridges
# ---------------------------------------------------------------------------


def _field(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _normalize_host(value: str | None) -> str:
    text = str(value or "").strip().lower().rstrip(".")
    if not text:
        return ""
    if "://" in text or "/" in text:
        host = domain_of(text)
    else:
        host = text.split(":", 1)[0]
        if host.startswith("www."):
            host = host[4:]
    return host


def is_excluded_domain_or_url(value: str | None) -> bool:
    """Strictly check `EXCLUDED_SITES` (domain, subdomain, or URL)."""
    if not value:
        return False
    raw = str(value).strip().lower()
    if not raw:
        return False
    host = _normalize_host(raw)
    if not host:
        return False
    if host in EXCLUDED_SITES or site_key(host) in EXCLUDED_SITES:
        return True
    return any(host == excl or host.endswith("." + excl) for excl in EXCLUDED_SITES)


def _canonicalize_url(url: str) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    if not raw.lower().startswith(("http://", "https://")):
        return raw
    try:
        from aeo.ranksim.hygiene import canonicalize_url

        return canonicalize_url(raw)
    except ModuleNotFoundError:
        try:
            return normalize_url(raw)
        except ValueError:
            return raw
    except ValueError:
        return raw


def _clean_and_classify(url: str, html: str, http_status: int = 200) -> Any:
    from aeo.ranksim.hygiene import clean_and_classify_html

    return clean_and_classify_html(url, html, http_status=http_status)


def _is_homepage(url: str) -> bool:
    path = (urlsplit(url).path or "/").lower()
    return path in {"", "/", "/index.html", "/index.htm"}


def _path_depth(url: str) -> int:
    path = urlsplit(url).path or "/"
    segments = [seg for seg in path.split("/") if seg]
    return len(segments)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _store_insert_page_version(
    store: Any,
    cleaned: Any,
    *,
    niche: str,
    snapshot_id: str,
    raw_html: str | None = None,
    etag: str | None = None,
    last_modified: str | None = None,
    captured_at: str | None = None,
) -> Any:
    """Call `WebStore.insert_page_version` matching any signature shape in the contract."""
    fn = store.insert_page_version
    sig = inspect.signature(fn)
    params = sig.parameters
    has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    stamp = captured_at or _utc_now_iso()

    scalar_fields: dict[str, Any] = {
        "url": _field(cleaned, "url", ""),
        "canonical_url": _field(cleaned, "canonical_url", ""),
        "domain": _field(cleaned, "domain", ""),
        "niche": niche,
        "snapshot_id": snapshot_id,
        "captured_at": stamp,
        "fetched_at": stamp,
        "raw_html": raw_html,
        "http_status": int(_field(cleaned, "http_status", 200) or 200),
        "quarantine_status": _field(cleaned, "quarantine_status", "clean"),
        "quarantine_reason": _field(cleaned, "quarantine_reason", None),
        "is_clean": bool(_field(cleaned, "is_clean", True)),
        "title": _field(cleaned, "title", ""),
        "h1": _field(cleaned, "h1", ""),
        "headings_text": _field(cleaned, "headings_text", ""),
        "main_text": _field(cleaned, "main_text", ""),
        "word_count": int(_field(cleaned, "word_count", 0) or 0),
        "table_count": int(_field(cleaned, "table_count", 0) or 0),
        "has_faq": bool(_field(cleaned, "has_faq", False)),
        "schema_types": list(_field(cleaned, "schema_types", ()) or ()),
        "updated_date": _field(cleaned, "updated_date", None),
        "raw_html_sha256": _field(cleaned, "raw_html_sha256", ""),
        "main_text_sha256": _field(cleaned, "main_text_sha256", ""),
        "simhash64": _field(cleaned, "simhash64", 0),
        "internal_link_count": int(_field(cleaned, "internal_link_count", 0) or 0),
        "external_link_count": int(_field(cleaned, "external_link_count", 0) or 0),
        "etag": etag,
        "last_modified": last_modified,
    }

    result_param = next(
        (name for name in ("result", "clean", "clean_result", "page", "cleaned", "html_result") if name in params),
        None,
    )
    if result_param is not None:
        kwargs = {k: v for k, v in scalar_fields.items() if (k in params or has_varkw) and k != result_param}
        kwargs[result_param] = cleaned
        return fn(**kwargs)

    positional = [
        name
        for name, p in params.items()
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    if len(positional) >= 1 and positional[0] == "snapshot_id" and "url" not in params:
        args = [snapshot_id]
        if len(positional) >= 2 and positional[1] == "niche":
            args.append(niche)
        if len(positional) >= 3:
            args.append(cleaned)
        extra = {
            k: v
            for k, v in scalar_fields.items()
            if (k in params or has_varkw) and k not in {"snapshot_id", "niche", positional[2] if len(positional) >= 3 else ""}
        }
        return fn(*args, **extra)

    kwargs = {k: v for k, v in scalar_fields.items() if k in params or has_varkw}
    return fn(**kwargs)


def _store_upsert_domain(store: Any, domain: str, *, niche: str, archetype: str) -> Any:
    fn = store.upsert_domain
    sig = inspect.signature(fn)
    params = sig.parameters
    has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    fields = {"niche": niche, "archetype": archetype}
    if has_varkw:
        return fn(domain, **fields)
    filtered = {k: v for k, v in fields.items() if k in params}
    if "domain_archetype" in params and "domain_archetype" not in filtered:
        filtered["domain_archetype"] = archetype
    return fn(domain, **filtered)


# ---------------------------------------------------------------------------
# 1. Domain Archetype Classifier
# ---------------------------------------------------------------------------


def classify_domain_archetype(domain: str) -> str:
    """Classify a domain into directory, forum, editorial, local_service, or vendor."""
    host = _normalize_host(domain)
    if not host:
        return ARCHETYPE_VENDOR
    root = site_key(host)
    candidates = {host, root}

    if candidates & DIRECTORY_DOMAINS:
        return ARCHETYPE_DIRECTORY
    if candidates & FORUM_DOMAINS:
        return ARCHETYPE_FORUM
    if candidates & EDITORIAL_DOMAINS:
        return ARCHETYPE_EDITORIAL

    if host.startswith(("forum.", "forums.", "community.", "discuss.", "boards.")):
        return ARCHETYPE_FORUM
    if host.endswith((".edu", ".gov")):
        return ARCHETYPE_EDITORIAL
    if any(token in host for token in ("wiki.", "encyclopedia", "magazine", "journal", "news.", "editorial")):
        return ARCHETYPE_EDITORIAL
    if any(token in host for token in ("directory", "yellowpages", "listings", "finda", "localguide")):
        return ARCHETYPE_DIRECTORY

    label = root.split(".")[0] if root else host.split(".")[0]
    if any(term in label for term in _LOCAL_SERVICE_TERMS):
        return ARCHETYPE_LOCAL_SERVICE

    return ARCHETYPE_VENDOR


# ---------------------------------------------------------------------------
# 2. Seed Discovery Helpers (from real SERP parquet / jsonl / scoreboard.db)
# ---------------------------------------------------------------------------


def _provider_is_synthetic(provider: str | None) -> bool:
    name = str(provider or "").strip().lower()
    if not name:
        return False
    if name in _SYNTHETIC_PROVIDERS:
        return True
    return any(name.startswith(prefix + "-") for prefix in _SYNTHETIC_PROVIDERS)


def _record_observation(
    buckets: dict[str, dict[str, Any]],
    *,
    url: str | None,
    domain_hint: str | None = None,
    query: str | None = None,
    rank: Any = None,
) -> None:
    raw_url = str(url or "").strip()
    if not raw_url or not raw_url.startswith(("http://", "https://")):
        return
    if is_excluded_domain_or_url(raw_url) or is_excluded_domain_or_url(domain_hint):
        return
    canon = _canonicalize_url(raw_url)
    if not canon or is_excluded_domain_or_url(canon):
        return
    host = _normalize_host(canon) or _normalize_host(domain_hint)
    if not host or is_excluded_domain_or_url(host):
        return

    parsed_rank: int | None = None
    if rank is not None and not isinstance(rank, bool):
        try:
            r_val = int(float(rank))
            if r_val >= 1:
                parsed_rank = r_val
        except (TypeError, ValueError):
            parsed_rank = None

    entry = buckets.get(host)
    if entry is None:
        entry = {
            "domain": host,
            "archetype": classify_domain_archetype(host),
            "url_ranks": {},
            "seed_urls": [],
            "serp_queries": [],
            "best_rank": None,
            "serp_hits": [],
        }
        buckets[host] = entry

    prev_url_rank = entry["url_ranks"].get(canon)
    if parsed_rank is not None:
        if prev_url_rank is None or parsed_rank < prev_url_rank:
            entry["url_ranks"][canon] = parsed_rank
        if entry["best_rank"] is None or parsed_rank < entry["best_rank"]:
            entry["best_rank"] = parsed_rank
    elif canon not in entry["url_ranks"]:
        entry["url_ranks"][canon] = None

    if canon not in entry["seed_urls"]:
        entry["seed_urls"].append(canon)

    q_text = " ".join(str(query or "").split())
    if q_text:
        if q_text not in entry["serp_queries"]:
            entry["serp_queries"].append(q_text)
        entry["serp_hits"].append({"query": q_text, "url": canon, "rank": parsed_rank})


def _matches_niche(row_niche: Any, want_niche: str | None) -> bool:
    if want_niche is None or not str(want_niche).strip():
        return True
    if row_niche is None or (isinstance(row_niche, float) and math.isnan(row_niche)):
        return True
    text = str(row_niche).strip()
    if not text:
        return True
    return text.lower() == str(want_niche).strip().lower()


def _ingest_parquet_file(path: Path, buckets: dict[str, dict[str, Any]], *, niche: str | None) -> None:
    import pyarrow.parquet as pq

    schema_names = set(pq.read_schema(path).names)
    wanted = [
        col
        for col in (
            "url",
            "best_url",
            "link",
            "domain",
            "site",
            "keyword",
            "query",
            "search",
            "rank",
            "position",
            "rank_absolute",
            "niche",
            "search_group",
            "category",
            "dataset",
        )
        if col in schema_names
    ]
    if not wanted:
        return
    df = pq.read_table(path, columns=wanted).to_pandas()
    if df.empty:
        return
    if "dataset" in df.columns:
        df = df[~df["dataset"].astype(str).str.lower().str.contains("synthetic", na=False)]
    niche_col = next((c for c in ("niche", "search_group", "category") if c in df.columns), None)
    if niche and niche_col is not None and df[niche_col].notna().any():
        want = str(niche).strip().lower()
        df = df[df[niche_col].astype(str).str.strip().str.lower() == want]
    url_col = next((c for c in ("url", "best_url", "link") if c in df.columns), None)
    if url_col is None:
        return
    dom_col = next((c for c in ("domain", "site") if c in df.columns), None)
    query_col = next((c for c in ("keyword", "query", "search") if c in df.columns), None)
    rank_col = next((c for c in ("rank", "position", "rank_absolute") if c in df.columns), None)

    for row in df.itertuples(index=False):
        rdict = row._asdict()
        _record_observation(
            buckets,
            url=rdict.get(url_col),
            domain_hint=rdict.get(dom_col) if dom_col else None,
            query=rdict.get(query_col) if query_col else None,
            rank=rdict.get(rank_col) if rank_col else None,
        )


def _ingest_json_records(records: Iterable[Mapping[str, Any]], buckets: dict[str, dict[str, Any]], *, niche: str | None) -> None:
    rows = list(records)
    has_niche_field = any(
        isinstance(r, Mapping) and any(r.get(k) for k in ("niche", "search_group", "category"))
        for r in rows
    )
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        if _provider_is_synthetic(row.get("provider")) or str(row.get("label") or "").upper() == "SYNTHETIC":
            continue
        if str(row.get("dataset") or "").lower().startswith("synth"):
            continue
        if niche and has_niche_field:
            row_niche = row.get("niche") or row.get("search_group") or row.get("category")
            if row_niche and not _matches_niche(row_niche, niche):
                continue
            if not row_niche:
                continue

        query = row.get("keyword") or row.get("query") or row.get("search")

        # Pull-like record with `hits`
        if isinstance(row.get("hits"), list):
            if row.get("ok") is False:
                continue
            for hit in row["hits"]:
                if not isinstance(hit, Mapping):
                    continue
                _record_observation(
                    buckets,
                    url=hit.get("url") or hit.get("link"),
                    domain_hint=hit.get("domain") or hit.get("site"),
                    query=query,
                    rank=hit.get("rank") or hit.get("position") or hit.get("rank_absolute"),
                )
            continue

        # Reading-like record with `positions`
        if isinstance(row.get("positions"), list):
            for pos in row["positions"]:
                if not isinstance(pos, Mapping):
                    continue
                _record_observation(
                    buckets,
                    url=pos.get("best_url") or pos.get("url"),
                    domain_hint=pos.get("site") or pos.get("domain"),
                    query=query,
                    rank=pos.get("position") or pos.get("rank"),
                )
            continue

        # Flat SERP row
        _record_observation(
            buckets,
            url=row.get("url") or row.get("best_url") or row.get("link"),
            domain_hint=row.get("domain") or row.get("site"),
            query=query,
            rank=row.get("rank") or row.get("position") or row.get("rank_absolute"),
        )


def _ingest_scoreboard_db(db_path: Path, buckets: dict[str, dict[str, Any]], *, niche: str | None) -> None:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        allowed_search_keys: set[str] | None = None
        if niche and "searches" in tables:
            want = str(niche).strip().lower()
            if "sites" in tables:
                rows = conn.execute(
                    "SELECT s.search_key, s.search_group, st.niche FROM searches s LEFT JOIN sites st ON s.site = st.site"
                ).fetchall()
            else:
                rows = conn.execute("SELECT search_key, search_group, NULL AS niche FROM searches").fetchall()
            has_any_niche = any((r["search_group"] or r["niche"]) for r in rows)
            if has_any_niche:
                allowed_search_keys = {
                    str(r["search_key"])
                    for r in rows
                    if str(r["search_group"] or "").strip().lower() == want
                    or str(r["niche"] or "").strip().lower() == want
                }

        if "readings" in tables and "reading_positions" in tables:
            query_sql = (
                "SELECT r.search, r.search_key, r.label, rp.site, rp.position, rp.best_url "
                "FROM reading_positions rp JOIN readings r ON rp.reading_id = r.reading_id "
                "WHERE UPPER(COALESCE(r.label, 'REAL')) = 'REAL'"
            )
            for row in conn.execute(query_sql).fetchall():
                if allowed_search_keys is not None and str(row["search_key"] or "") not in allowed_search_keys:
                    continue
                _record_observation(
                    buckets,
                    url=row["best_url"],
                    domain_hint=row["site"],
                    query=row["search"],
                    rank=row["position"],
                )

        if "pulls" in tables:
            for row in conn.execute("SELECT provider, search, search_key, ok, hits FROM pulls").fetchall():
                if not row["ok"] or _provider_is_synthetic(row["provider"]):
                    continue
                if allowed_search_keys is not None and str(row["search_key"] or "") not in allowed_search_keys:
                    continue
                raw_hits = row["hits"]
                if isinstance(raw_hits, str):
                    try:
                        hits = json.loads(raw_hits)
                    except json.JSONDecodeError:
                        continue
                elif isinstance(raw_hits, list):
                    hits = raw_hits
                else:
                    continue
                for hit in hits:
                    if not isinstance(hit, Mapping):
                        continue
                    _record_observation(
                        buckets,
                        url=hit.get("url") or hit.get("link"),
                        domain_hint=hit.get("domain") or hit.get("site"),
                        query=row["search"],
                        rank=hit.get("rank") or hit.get("position") or hit.get("rank_absolute"),
                    )
    finally:
        conn.close()


def discover_domains_from_panel(
    panel_dir: Path | str,
    *,
    niche: str | None = None,
    max_domains: int = 200,
) -> list[dict[str, Any]]:
    """Discover real ranking domains and SERP seed URLs from panel parquet/jsonl or scoreboard.db.

    Never guesses domains and strictly excludes `EXCLUDED_SITES`.
    """
    if max_domains <= 0:
        return []
    target = Path(panel_dir)
    if not target.exists():
        return []

    buckets: dict[str, dict[str, Any]] = {}

    if target.is_file():
        suffix = target.suffix.lower()
        if suffix == ".parquet":
            _ingest_parquet_file(target, buckets, niche=niche)
        elif suffix in {".db", ".sqlite", ".sqlite3"}:
            _ingest_scoreboard_db(target, buckets, niche=niche)
        elif suffix == ".jsonl":
            with target.open("r", encoding="utf-8", errors="replace") as handle:
                records = []
                for line in handle:
                    line = line.strip()
                    if line:
                        try:
                            records.append(json.loads(line))
                        except json.JSONDecodeError:
                            continue
                _ingest_json_records(records, buckets, niche=niche)
        elif suffix == ".json":
            try:
                loaded = json.loads(target.read_text(encoding="utf-8", errors="replace"))
            except json.JSONDecodeError:
                loaded = []
            if isinstance(loaded, list):
                _ingest_json_records(loaded, buckets, niche=niche)
            elif isinstance(loaded, dict):
                _ingest_json_records([loaded], buckets, niche=niche)
    else:
        for pq_file in sorted(target.rglob("*.parquet")):
            _ingest_parquet_file(pq_file, buckets, niche=niche)

        for jl_file in sorted(target.rglob("*.jsonl")):
            records = []
            with jl_file.open("r", encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    line = line.strip()
                    if line:
                        try:
                            records.append(json.loads(line))
                        except json.JSONDecodeError:
                            continue
            _ingest_json_records(records, buckets, niche=niche)

        for db_name in ("scoreboard.db", "category_web.db"):
            candidate = target / db_name
            if candidate.is_file():
                _ingest_scoreboard_db(candidate, buckets, niche=niche)
        for db_file in sorted(target.glob("*.db")) + sorted(target.glob("*.sqlite")):
            if db_file.name not in {"scoreboard.db", "category_web.db"}:
                _ingest_scoreboard_db(db_file, buckets, niche=niche)

    results: list[dict[str, Any]] = []
    for dom, entry in buckets.items():
        if is_excluded_domain_or_url(dom):
            continue
        # Sort seed URLs by best observed rank on that URL, then path depth, then URL
        url_ranks: dict[str, int | None] = entry["url_ranks"]
        sorted_urls = sorted(
            entry["seed_urls"],
            key=lambda u: (url_ranks.get(u) is None, url_ranks.get(u) or 999999, _path_depth(u), u),
        )
        results.append(
            {
                "domain": dom,
                "archetype": entry["archetype"],
                "seed_urls": sorted_urls,
                "serp_queries": entry["serp_queries"],
                "best_rank": entry["best_rank"],
                "serp_hits": entry["serp_hits"],
            }
        )

    results.sort(key=lambda item: (item["best_rank"] is None, item["best_rank"] or 999999, -len(item["serp_queries"]), item["domain"]))
    return results[:max_domains]


# ---------------------------------------------------------------------------
# 3. Async Polite Category Web Crawler
# ---------------------------------------------------------------------------


def _normalize_fetch_result(url: str, raw: Any) -> dict[str, Any]:
    """Normalize mock or httpx fetch outputs to a uniform dict."""
    if raw is None:
        return {"status_code": 404, "html": "", "headers": {}, "final_url": url, "error": "empty response"}
    if isinstance(raw, str):
        return {"status_code": 200, "html": raw, "headers": {}, "final_url": url, "error": None}
    if isinstance(raw, tuple):
        if len(raw) == 2:
            a, b = raw
            if isinstance(a, int):
                return {"status_code": a, "html": str(b or ""), "headers": {}, "final_url": url, "error": None}
            if isinstance(b, int):
                return {"status_code": b, "html": str(a or ""), "headers": {}, "final_url": url, "error": None}
            # linkgraph style (html, "fetched"|"blocked"|"error")
            status_str = str(b or "").lower()
            if status_str == "blocked":
                return {"status_code": 403, "html": "", "headers": {}, "final_url": url, "error": "blocked"}
            if status_str.startswith("error"):
                return {"status_code": 500, "html": "", "headers": {}, "final_url": url, "error": status_str}
            return {"status_code": 200, "html": str(a or ""), "headers": {}, "final_url": url, "error": None}
        if len(raw) >= 3:
            status_code = int(raw[0])
            html = str(raw[1] or "")
            headers = dict(raw[2] or {}) if isinstance(raw[2], Mapping) else {}
            return {"status_code": status_code, "html": html, "headers": headers, "final_url": url, "error": None}
    if isinstance(raw, Mapping):
        status_code = int(raw.get("status_code") if raw.get("status_code") is not None else raw.get("status", 200))
        html = raw.get("html")
        if html is None:
            html = raw.get("text")
        if html is None:
            html = raw.get("body")
        if html is None:
            html = raw.get("content") or ""
        headers = {str(k).lower(): str(v) for k, v in (raw.get("headers") or {}).items()}
        if raw.get("etag") and "etag" not in headers:
            headers["etag"] = str(raw["etag"])
        if raw.get("last_modified") and "last-modified" not in headers:
            headers["last-modified"] = str(raw["last_modified"])
        final_url = str(raw.get("final_url") or raw.get("url") or url)
        error = raw.get("error")
        return {"status_code": status_code, "html": str(html or ""), "headers": headers, "final_url": final_url, "error": error}

    # Object-like response (httpx.Response or custom FakeResponse)
    status_code = int(getattr(raw, "status_code", getattr(raw, "status", 200)) or 200)
    html = getattr(raw, "html", None)
    if html is None:
        html = getattr(raw, "text", None)
    if html is None:
        html = getattr(raw, "body", "")
    raw_headers = getattr(raw, "headers", None) or {}
    headers = {str(k).lower(): str(v) for k, v in dict(raw_headers).items()}
    final_url = str(getattr(raw, "final_url", None) or getattr(raw, "url", None) or url)
    error = getattr(raw, "error", None)
    return {"status_code": status_code, "html": str(html or ""), "headers": headers, "final_url": final_url, "error": error}


class _PoliteAsyncFetcher:
    """Async HTTP + robots + per-host politeness wrapper supporting real httpx or injected fetcher."""

    def __init__(
        self,
        *,
        fetcher: Callable | None,
        user_agent: str,
        per_host_delay: float,
        concurrency: int,
        timeout: float,
        allow_private: bool,
    ) -> None:
        self.fetcher = fetcher
        self.user_agent = user_agent
        self.per_host_delay = max(0.0, float(per_host_delay))
        self.global_sem = asyncio.Semaphore(max(1, int(concurrency)))
        self.allow_private = allow_private
        self._client: httpx.Client | None = None
        if fetcher is None:
            self._client = httpx.Client(
                timeout=httpx.Timeout(timeout),
                follow_redirects=False,
                limits=httpx.Limits(max_connections=max(20, int(concurrency)), max_keepalive_connections=20),
                headers={
                    "User-Agent": user_agent,
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                },
            )
        self._host_locks: dict[str, asyncio.Lock] = {}
        self._last_fetch: dict[str, float] = {}
        self._robots_cache: dict[str, tuple[Any, list[str]]] = {}
        self._robots_locks: dict[str, asyncio.Lock] = {}

        self._accepts_headers = False
        if fetcher is not None:
            try:
                sig = inspect.signature(fetcher)
                self._accepts_headers = "headers" in sig.parameters or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
                )
            except (TypeError, ValueError):
                self._accepts_headers = False

    async def close(self) -> None:
        if self._client is not None:
            self._client.close()

    def _host_lock(self, origin: str) -> asyncio.Lock:
        lock = self._host_locks.get(origin)
        if lock is None:
            lock = asyncio.Lock()
            self._host_locks[origin] = lock
        return lock

    def _robots_lock(self, origin: str) -> asyncio.Lock:
        lock = self._robots_locks.get(origin)
        if lock is None:
            lock = asyncio.Lock()
            self._robots_locks[origin] = lock
        return lock

    def _sync_http_get(self, url: str, headers: dict[str, str] | None = None) -> dict[str, Any]:
        assert self._client is not None
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            current = assert_safe_url(current, allow_private=self.allow_private, resolve=True, keep_trailing_slash=True)
            if is_excluded_domain_or_url(current):
                return {"status_code": 0, "html": "", "headers": {}, "final_url": current, "error": "excluded redirect"}
            req_headers = dict(headers or {})
            resp = self._client.get(current, headers=req_headers)
            if resp.status_code in {301, 302, 303, 307, 308}:
                loc = resp.headers.get("location")
                if loc:
                    current = urljoin(current, loc)
                    continue
            resp_headers = {str(k).lower(): str(v) for k, v in resp.headers.items()}
            ctype = resp_headers.get("content-type", "")
            if resp.status_code == 304:
                return {"status_code": 304, "html": "", "headers": resp_headers, "final_url": current, "error": None}
            if ctype and not any(k in ctype.lower() for k in ("html", "xml", "text/plain")):
                return {
                    "status_code": resp.status_code,
                    "html": "",
                    "headers": resp_headers,
                    "final_url": current,
                    "error": f"unsupported content type {ctype.split(';')[0]}",
                }
            body = resp.content[:MAX_FETCH_BYTES].decode(resp.encoding or "utf-8", errors="replace")
            return {"status_code": resp.status_code, "html": body, "headers": resp_headers, "final_url": current, "error": None}
        return {"status_code": 0, "html": "", "headers": {}, "final_url": current, "error": "too many redirects"}

    async def _raw_get(self, url: str, headers: dict[str, str] | None = None) -> dict[str, Any]:
        if is_excluded_domain_or_url(url):
            return {"status_code": 0, "html": "", "headers": {}, "final_url": url, "error": "excluded site"}

        if self.fetcher is not None:
            assert_safe_url(url, allow_private=self.allow_private, resolve=False)
            async with self.global_sem:
                if self._accepts_headers:
                    res = self.fetcher(url, headers=dict(headers or {}))
                else:
                    res = self.fetcher(url)
                if inspect.isawaitable(res):
                    res = await res
            return _normalize_fetch_result(url, res)

        async with self.global_sem:
            return await asyncio.to_thread(self._sync_http_get, url, headers)

    async def get_robots(self, origin: str) -> tuple[Any, list[str]]:
        if origin in self._robots_cache:
            return self._robots_cache[origin]
        async with self._robots_lock(origin):
            if origin in self._robots_cache:
                return self._robots_cache[origin]
            robots_url = f"{origin}/robots.txt"
            if is_excluded_domain_or_url(robots_url):
                self._robots_cache[origin] = (None, [])
                return None, []
            try:
                res = await self._raw_get(robots_url)
            except (httpx.HTTPError, UnsafeURL, ValueError, Exception):  # noqa: BLE001
                self._robots_cache[origin] = (None, [])
                return None, []
            if res["status_code"] >= 400 or not res["html"]:
                parser = parse_robots("")
                self._robots_cache[origin] = (parser, [])
                return parser, []
            body = res["html"]
            parser = parse_robots(body)
            sitemaps = [m.group(1).strip() for m in _SITEMAP_RE.finditer(body) if m.group(1).strip()]
            self._robots_cache[origin] = (parser, sitemaps)
            return parser, sitemaps

    async def fetch_polite(self, url: str, *, headers: dict[str, str] | None = None, check_robots: bool = True) -> dict[str, Any]:
        if is_excluded_domain_or_url(url):
            return {"status_code": 0, "html": "", "headers": {}, "final_url": url, "error": "excluded site", "blocked": True}
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"

        parser = None
        if check_robots:
            parser, _ = await self.get_robots(origin)
            if parser is not None and not parser.can_fetch(self.user_agent, url):
                return {
                    "status_code": 0,
                    "html": "",
                    "headers": {},
                    "final_url": url,
                    "error": "Blocked by robots.txt",
                    "blocked": True,
                }

        delay = self.per_host_delay
        if parser is not None:
            robots_delay = crawl_delay_seconds(parser, self.user_agent)
            if robots_delay is not None:
                delay = max(delay, robots_delay)

        async with self._host_lock(origin):
            if delay > 0:
                elapsed = time.monotonic() - self._last_fetch.get(origin, 0.0)
                if elapsed < delay:
                    await asyncio.sleep(delay - elapsed)
            try:
                res = await self._raw_get(url, headers=headers)
            except (httpx.HTTPError, UnsafeURL, ValueError, Exception) as exc:  # noqa: BLE001
                res = {"status_code": 0, "html": "", "headers": {}, "final_url": url, "error": str(exc)}
            finally:
                self._last_fetch[origin] = time.monotonic()
            res.setdefault("blocked", False)
            return res


async def _collect_sitemap_urls(
    fetcher: _PoliteAsyncFetcher,
    origin: str,
    domain: str,
    robot_sitemaps: list[str],
    cap: int,
) -> tuple[list[str], int]:
    """Recursively parse `sitemap.xml` and nested `<sitemapindex>` files."""
    candidates: list[str] = [f"{origin}/sitemap.xml"]
    for sm in robot_sitemaps:
        if sm not in candidates and _normalize_host(sm) == domain:
            candidates.append(sm)

    seen_sitemaps: set[str] = set()
    collected: list[str] = []
    seen_urls: set[str] = set()
    parsed_count = 0

    async def walk(sm_url: str, depth: int) -> None:
        nonlocal parsed_count
        if len(collected) >= cap or depth > MAX_SITEMAP_DEPTH:
            return
        canon_sm = _canonicalize_url(sm_url) or sm_url
        if canon_sm in seen_sitemaps or is_excluded_domain_or_url(canon_sm):
            return
        seen_sitemaps.add(canon_sm)

        res = await fetcher.fetch_polite(canon_sm, check_robots=True)
        if res.get("blocked") or res.get("error") or res.get("status_code", 0) >= 400 or not res.get("html"):
            return
        try:
            kind, locs = parse_sitemap(res["html"])
        except ValueError:
            return
        parsed_count += 1
        if kind == "urlset":
            for loc in locs:
                if is_excluded_domain_or_url(loc):
                    continue
                if _normalize_host(loc) != domain and site_key(loc) != site_key(domain):
                    continue
                canon = _canonicalize_url(loc)
                if canon and canon not in seen_urls:
                    seen_urls.add(canon)
                    collected.append(canon)
                    if len(collected) >= cap:
                        return
        elif kind == "index":
            for child in locs:
                if len(collected) >= cap:
                    return
                if is_excluded_domain_or_url(child):
                    continue
                await walk(child, depth + 1)

    for sm_url in candidates:
        if len(collected) >= cap:
            break
        await walk(sm_url, 0)

    return collected[:cap], parsed_count


def _parse_seed_inputs(seeds: Sequence[dict | str]) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], int]:
    """Normalize `seeds` (dicts or URLs) into per-domain plans and SERP rank edges."""
    by_domain: dict[str, dict[str, Any]] = {}
    serp_edges: list[dict[str, Any]] = []
    seen_serp_keys: set[tuple[str, str]] = set()
    skipped_excluded = 0

    def ensure_domain(dom: str, best_rank: int | None = None) -> dict[str, Any]:
        entry = by_domain.get(dom)
        if entry is None:
            entry = {
                "domain": dom,
                "archetype": classify_domain_archetype(dom),
                "seed_urls": [],
                "best_rank": best_rank,
            }
            by_domain[dom] = entry
        elif best_rank is not None and (entry["best_rank"] is None or best_rank < entry["best_rank"]):
            entry["best_rank"] = best_rank
        return entry

    def add_seed_url(raw_url: str, dom_hint: str | None = None, rank: int | None = None) -> tuple[str, str] | None:
        nonlocal skipped_excluded
        if is_excluded_domain_or_url(raw_url) or is_excluded_domain_or_url(dom_hint):
            skipped_excluded += 1
            return None
        canon = _canonicalize_url(raw_url)
        if not canon or not canon.startswith(("http://", "https://")) or is_excluded_domain_or_url(canon):
            if raw_url and is_excluded_domain_or_url(raw_url):
                skipped_excluded += 1
            return None
        dom = _normalize_host(canon) or _normalize_host(dom_hint)
        if not dom or is_excluded_domain_or_url(dom):
            skipped_excluded += 1
            return None
        entry = ensure_domain(dom, rank)
        if canon not in entry["seed_urls"]:
            entry["seed_urls"].append(canon)
        return dom, canon

    for item in seeds:
        if isinstance(item, str):
            add_seed_url(item)
            continue
        if not isinstance(item, Mapping):
            continue
        dom_hint = item.get("domain") or item.get("site")
        if is_excluded_domain_or_url(dom_hint):
            skipped_excluded += 1
            continue
        best_rank = item.get("best_rank") or item.get("rank")
        parsed_best: int | None = None
        if best_rank is not None and not isinstance(best_rank, bool):
            try:
                parsed_best = int(best_rank)
            except (TypeError, ValueError):
                parsed_best = None

        urls = list(item.get("seed_urls") or [])
        single_url = item.get("url") or item.get("seed_url")
        if single_url:
            urls.append(single_url)

        added_urls: list[str] = []
        for u in urls:
            res = add_seed_url(str(u), dom_hint, parsed_best)
            if res is not None:
                added_urls.append(res[1])

        # Record explicit serp_hits if provided
        for hit in item.get("serp_hits") or ():
            if not isinstance(hit, Mapping):
                continue
            q = " ".join(str(hit.get("query") or "").split())
            hu = _canonicalize_url(str(hit.get("url") or ""))
            hr = hit.get("rank")
            if not q or not hu or is_excluded_domain_or_url(hu):
                continue
            rank_int = int(hr) if isinstance(hr, (int, float)) and not isinstance(hr, bool) and int(hr) >= 1 else None
            key = (q, hu)
            if key not in seen_serp_keys:
                seen_serp_keys.add(key)
                serp_edges.append(
                    {
                        "source_url": f"serp:{q}",
                        "target_url": hu,
                        "source_domain": "",
                        "target_domain": _normalize_host(hu),
                        "edge_type": "serp_rank",
                        "anchor": q,
                        "weight": (1.0 / float(rank_int)) if rank_int else 1.0,
                        "rank": rank_int,
                        "query": q,
                    }
                )

        # Fallback: single query or serp_queries attached directly to seed dict
        if not item.get("serp_hits"):
            queries = list(item.get("serp_queries") or [])
            if item.get("query"):
                queries.append(str(item["query"]))
            for q_raw in queries:
                q = " ".join(str(q_raw or "").split())
                if not q:
                    continue
                for target_u in added_urls[:1]:
                    key = (q, target_u)
                    if key not in seen_serp_keys:
                        seen_serp_keys.add(key)
                        serp_edges.append(
                            {
                                "source_url": f"serp:{q}",
                                "target_url": target_u,
                                "source_domain": "",
                                "target_domain": _normalize_host(target_u),
                                "edge_type": "serp_rank",
                                "anchor": q,
                                "weight": (1.0 / float(parsed_best)) if parsed_best else 1.0,
                                "rank": parsed_best,
                                "query": q,
                            }
                        )

    return by_domain, serp_edges, skipped_excluded


async def crawl_category_web(
    seeds: Sequence[dict | str] | None = None,
    store: Any = None,
    niche: str = "",
    snapshot_id: str = "",
    vendor_cap: int = 300,
    directory_cap: int = 50,
    max_depth: int = 3,
    concurrency: int = 20,
    per_host_delay: float = 1.0,
    fetcher: Callable | None = None,
    *,
    seed_urls: Sequence[dict | str] | None = None,
    user_agent: str = DEFAULT_USER_AGENT,
    timeout: float = 20.0,
    allow_private: bool = False,
) -> dict[str, Any]:
    """Asynchronously crawl a category web politely into `WebStore`.

    - Checks `EXCLUDED_SITES` before every fetch.
    - Respects `robots.txt` (`aeo.crawl.robots`).
    - Sends `If-None-Match` / `If-Modified-Since` from `store.latest_version(url)` and skips re-parsing on HTTP 304.
    - `vendor` / `local_service` / `editorial`: tries `sitemap.xml` (including nested `<sitemapindex>`) + BFS up to `max_depth`, capped at `vendor_cap`.
    - `directory` / `forum`: NEVER crawls sitemaps; fetches ONLY SERP-observed seed URLs, capped at `directory_cap`.
    """
    if store is None:
        raise ValueError("store (WebStore) is required")
    effective_seeds = list(seeds if seeds is not None else (seed_urls or ()))
    domain_plans, serp_edges, skipped_excluded = _parse_seed_inputs(effective_seeds)

    summary: dict[str, Any] = {
        "niche": niche,
        "snapshot_id": snapshot_id,
        "domains_seen": len(domain_plans),
        "pages_fetched": 0,
        "pages_clean": 0,
        "pages_quarantined": 0,
        "pages_not_modified": 0,
        "pages_blocked_robots": 0,
        "pages_failed": 0,
        "skipped_excluded": skipped_excluded,
        "edges_written": 0,
        "serp_edges_written": 0,
        "sitemaps_parsed": 0,
    }

    if serp_edges:
        store.insert_edges(snapshot_id, niche, serp_edges)
        summary["serp_edges_written"] = len(serp_edges)

    if not domain_plans:
        return summary

    polite = _PoliteAsyncFetcher(
        fetcher=fetcher,
        user_agent=user_agent,
        per_host_delay=per_host_delay,
        concurrency=concurrency,
        timeout=timeout,
        allow_private=allow_private,
    )

    async def crawl_domain(plan: dict[str, Any]) -> None:
        dom = plan["domain"]
        if is_excluded_domain_or_url(dom):
            summary["skipped_excluded"] += 1
            return

        archetype = plan["archetype"]
        is_restricted = archetype in {ARCHETYPE_DIRECTORY, ARCHETYPE_FORUM}
        cap = max(0, int(directory_cap if is_restricted else vendor_cap))

        _store_upsert_domain(
            store,
            dom,
            niche=niche,
            archetype=archetype,
        )

        if cap == 0 or not plan["seed_urls"]:
            return

        first_parts = urlsplit(plan["seed_urls"][0])
        origin = f"{first_parts.scheme}://{first_parts.netloc}"

        queue: deque[tuple[str, int]] = deque()
        queued: set[str] = set()
        for seed_u in plan["seed_urls"]:
            if is_excluded_domain_or_url(seed_u):
                summary["skipped_excluded"] += 1
                continue
            if seed_u not in queued:
                queued.add(seed_u)
                queue.append((seed_u, 0))

        # Sitemap discovery ONLY for vendor / local_service / editorial
        if not is_restricted:
            parser, robot_sitemaps = await polite.get_robots(origin)
            _ = parser
            sm_urls, sm_count = await _collect_sitemap_urls(polite, origin, dom, robot_sitemaps, cap=cap)
            summary["sitemaps_parsed"] += sm_count
            sm_depth = 1 if max_depth >= 1 else 0
            for sm_u in sm_urls:
                if is_excluded_domain_or_url(sm_u):
                    summary["skipped_excluded"] += 1
                    continue
                if sm_u not in queued:
                    queued.add(sm_u)
                    queue.append((sm_u, sm_depth))

        fetched_for_domain = 0
        while queue and fetched_for_domain < cap:
            url, depth = queue.popleft()
            if is_excluded_domain_or_url(url):
                summary["skipped_excluded"] += 1
                continue
            if depth > max_depth and not is_restricted:
                continue

            # Conditional GET headers from latest stored version
            req_headers: dict[str, str] = {}
            latest = store.latest_version(url, clean_only=True)
            if latest is not None:
                etag = _field(latest, "etag")
                last_mod = _field(latest, "last_modified")
                if etag:
                    req_headers["If-None-Match"] = str(etag)
                if last_mod:
                    req_headers["If-Modified-Since"] = str(last_mod)

            res = await polite.fetch_polite(url, headers=req_headers, check_robots=True)
            if res.get("blocked"):
                summary["pages_blocked_robots"] += 1
                continue

            fetched_for_domain += 1
            summary["pages_fetched"] += 1
            status_code = int(res.get("status_code") or 0)

            if status_code == 304:
                summary["pages_not_modified"] += 1
                if not is_restricted and depth < max_depth:
                    existing_edges = store.list_edges(niche=niche, edge_types=["internal_body", "internal_nav"]) or []
                    for edge in existing_edges:
                        src_e = _canonicalize_url(_field(edge, "source_url") or _field(edge, "source") or "")
                        if src_e != url:
                            continue
                        nxt_e = _canonicalize_url(_field(edge, "target_url") or _field(edge, "target") or "")
                        if nxt_e and _normalize_host(nxt_e) == dom and not is_excluded_domain_or_url(nxt_e) and nxt_e not in queued:
                            queued.add(nxt_e)
                            queue.append((nxt_e, depth + 1))
                continue

            if status_code == 0 and res.get("error"):
                summary["pages_failed"] += 1
                continue

            final_url = _canonicalize_url(res.get("final_url") or url) or url
            if is_excluded_domain_or_url(final_url):
                summary["skipped_excluded"] += 1
                continue

            html = res.get("html") or ""
            try:
                cleaned = _clean_and_classify(url, html, http_status=status_code)
            except ValueError as exc:
                if "excluded" in str(exc).lower():
                    summary["skipped_excluded"] += 1
                    continue
                raise
            resp_headers = res.get("headers") or {}
            _store_insert_page_version(
                store,
                cleaned,
                niche=niche,
                snapshot_id=snapshot_id,
                raw_html=html,
                etag=resp_headers.get("etag"),
                last_modified=resp_headers.get("last-modified"),
                captured_at=_utc_now_iso(),
            )

            if not getattr(cleaned, "is_clean", False):
                summary["pages_quarantined"] += 1
                continue

            summary["pages_clean"] += 1
            source_url = _canonicalize_url(_field(cleaned, "url") or url) or url
            source_dom = _normalize_host(source_url) or dom

            out_edges: list[dict[str, Any]] = []
            seen_edge_keys: set[tuple[str, str, str]] = set()
            bfs_candidates: list[str] = []

            for link in _field(cleaned, "links", ()) or ():
                target_raw = _field(link, "url")
                if not target_raw or is_excluded_domain_or_url(target_raw):
                    continue
                target_url = _canonicalize_url(target_raw)
                if not target_url or not target_url.startswith(("http://", "https://")) or is_excluded_domain_or_url(target_url):
                    continue
                target_dom = _normalize_host(target_url) or _normalize_host(_field(link, "domain"))
                if not target_dom or is_excluded_domain_or_url(target_dom):
                    continue

                edge_type = str(_field(link, "edge_type") or "")
                if edge_type not in {"internal_body", "internal_nav", "cross_domain"}:
                    edge_type = "internal_body" if target_dom == source_dom else "cross_domain"
                anchor = str(_field(link, "anchor") or "").strip()
                weight = 3.0 if edge_type == "internal_body" else 1.0

                ekey = (source_url, target_url, edge_type)
                if ekey not in seen_edge_keys:
                    seen_edge_keys.add(ekey)
                    out_edges.append(
                        {
                            "source_url": source_url,
                            "target_url": target_url,
                            "source_domain": source_dom,
                            "target_domain": target_dom,
                            "edge_type": edge_type,
                            "anchor": anchor,
                            "weight": weight,
                        }
                    )

                if not is_restricted and edge_type in {"internal_body", "internal_nav"} and target_dom == dom:
                    bfs_candidates.append(target_url)

            store.replace_edges_for_source(snapshot_id, niche, source_url, out_edges)
            summary["edges_written"] += len(out_edges)

            if not is_restricted and depth < max_depth:
                for next_url in bfs_candidates:
                    if next_url not in queued:
                        queued.add(next_url)
                        queue.append((next_url, depth + 1))

    try:
        await asyncio.gather(*(crawl_domain(plan) for plan in domain_plans.values()))
    finally:
        await polite.close()

    return summary


def crawl_category_web_sync(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """Synchronous convenience wrapper around `crawl_category_web`."""
    return asyncio.run(crawl_category_web(*args, **kwargs))


# ---------------------------------------------------------------------------
# 4. Semantic Embeddings, Topic Clustering & Semantic k-NN Edges
# ---------------------------------------------------------------------------


def _page_embed_text(version: Any) -> str:
    title = str(_field(version, "title") or "").strip()
    h1 = str(_field(version, "h1") or "").strip()
    headings = str(_field(version, "headings_text") or "").strip()
    body = str(_field(version, "main_text") or "")[:2000].strip()
    return " ".join(part for part in (title, h1, headings, body) if part).strip()


def _embed_texts(
    texts: Sequence[str],
    *,
    backend: str = "tfidf",
    n_components: int = 128,
) -> np.ndarray:
    """Embed texts into an L2-normalized `(N, D)` float64 array (CPU-only TF-IDF + SVD by default)."""
    n_docs = len(texts)
    if n_docs == 0:
        return np.zeros((0, 1), dtype=np.float64)

    if backend == "sentence_transformers":
        from sentence_transformers import SentenceTransformer

        model = SentenceTransformer("all-MiniLM-L6-v2")
        vecs = np.asarray(model.encode(list(texts), normalize_embeddings=True), dtype=np.float64)
        return vecs

    clean_texts = [t if t.strip() else "" for t in texts]
    try:
        vec = TfidfVectorizer(
            max_features=12000,
            stop_words="english",
            ngram_range=(1, 2),
            sublinear_tf=True,
            min_df=1,
        )
        tfidf = vec.fit_transform(clean_texts)
    except ValueError:
        try:
            vec = TfidfVectorizer(token_pattern=r"(?u)\b\w+\b", min_df=1, sublinear_tf=True)
            tfidf = vec.fit_transform(clean_texts)
        except ValueError:
            return np.zeros((n_docs, 1), dtype=np.float64)

    n_features = int(tfidf.shape[1])
    if n_features == 0:
        return np.zeros((n_docs, 1), dtype=np.float64)

    if n_docs >= 4 and n_features >= 4:
        k = max(1, min(int(n_components), n_docs - 1, n_features - 1))
        svd = TruncatedSVD(n_components=k, random_state=42)
        dense = svd.fit_transform(tfidf)
    else:
        dense = tfidf.toarray()

    dense = np.asarray(dense, dtype=np.float64)
    return normalize(dense, norm="l2", axis=1)


def _cluster_embeddings(embeddings: np.ndarray) -> np.ndarray:
    """Cluster normalized embeddings into semantic topic clusters deterministically."""
    n_docs = len(embeddings)
    if n_docs == 0:
        return np.zeros((0,), dtype=int)
    if n_docs == 1:
        return np.zeros((1,), dtype=int)

    unique_rows = len(np.unique(np.round(embeddings, 6), axis=0))
    if unique_rows <= 1:
        return np.zeros((n_docs,), dtype=int)

    k = min(max(2, round(math.sqrt(n_docs))), 12, unique_rows)
    if k <= 1:
        return np.zeros((n_docs,), dtype=int)
    km = KMeans(n_clusters=k, n_init=10, random_state=42)
    return km.fit_predict(embeddings).astype(int)


def build_semantic_edges(
    store: Any,
    *,
    niche: str,
    snapshot_id: str,
    top_k: int = 5,
    min_cosine: float = 0.55,
    backend: str = "tfidf",
    n_components: int = 128,
) -> int:
    """Compute top-k cosine neighbors across clean niche pages and write `semantic_knn` edges."""
    if top_k <= 0:
        return 0
    raw_versions = store.list_latest_clean_versions(niche=niche) or []
    versions = [
        v
        for v in raw_versions
        if not is_excluded_domain_or_url(_field(v, "url")) and not is_excluded_domain_or_url(_field(v, "domain"))
    ]
    if len(versions) < 2:
        return 0

    urls = [_canonicalize_url(_field(v, "url", "")) for v in versions]
    domains = [_normalize_host(_field(v, "domain")) or _normalize_host(u) for v, u in zip(versions, urls)]
    texts = [_page_embed_text(v) for v in versions]

    emb = _embed_texts(texts, backend=backend, n_components=n_components)
    sim = np.clip(emb @ emb.T, -1.0, 1.0)
    np.fill_diagonal(sim, -1.0)

    edges: list[dict[str, Any]] = []
    n_docs = len(urls)
    k = min(int(top_k), n_docs - 1)
    for i in range(n_docs):
        row = sim[i]
        # Partial sort descending
        ranked_idx = np.argsort(-row, kind="mergesort")[:k]
        for j in ranked_idx:
            score = float(row[j])
            if score < min_cosine:
                break
            if urls[i] == urls[j]:
                continue
            edges.append(
                {
                    "source_url": urls[i],
                    "target_url": urls[j],
                    "source_domain": domains[i],
                    "target_domain": domains[j],
                    "edge_type": "semantic_knn",
                    "anchor": "",
                    "weight": round(score, 6),
                }
            )

    if edges:
        store.insert_edges(snapshot_id, niche, edges)
    return len(edges)


# ---------------------------------------------------------------------------
# 5. Category Web Graph Features & Anchor BM25 Helper
# ---------------------------------------------------------------------------


def score_anchor_bm25(query: str, anchor_texts: Mapping[str, str], *, k1: float = 1.5, b: float = 0.75) -> dict[str, float]:
    """Compute Okapi BM25 scores for `query` over incoming body anchor text per URL."""
    urls = list(anchor_texts.keys())
    if not urls:
        return {}
    q_terms = tokenize_for_search(query)
    if not q_terms:
        return {u: 0.0 for u in urls}

    tokenized: dict[str, list[str]] = {u: tokenize_for_search(anchor_texts[u] or "") for u in urls}
    lengths = [len(toks) for toks in tokenized.values()]
    avg_len = (sum(lengths) / len(lengths)) if lengths else 0.0
    if avg_len <= 0.0:
        return {u: 0.0 for u in urls}

    doc_freq: Counter[str] = Counter()
    for toks in tokenized.values():
        for term in set(toks):
            doc_freq[term] += 1

    n_docs = len(urls)
    scores: dict[str, float] = {}
    for u in urls:
        toks = tokenized[u]
        if not toks:
            scores[u] = 0.0
            continue
        tf_counts = Counter(toks)
        dl = len(toks)
        total = 0.0
        for term in q_terms:
            tf = tf_counts.get(term, 0)
            if tf == 0:
                continue
            df = doc_freq.get(term, 0)
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
            denom = tf + k1 * (1.0 - b + b * (dl / avg_len))
            total += idf * (tf * (k1 + 1.0)) / max(denom, 1e-12)
        scores[u] = float(total)
    return scores


def _weighted_domain_pagerank(
    nodes: Sequence[str],
    weighted_edges: Mapping[str, Mapping[str, float]],
    *,
    damping: float = 0.85,
    iterations: int = 40,
) -> dict[str, float]:
    """Weighted PageRank over a single domain's pages (`internal_body`=3.0 vs `internal_nav`=1.0)."""
    n = len(nodes)
    if n == 0:
        return {}
    if n == 1:
        return {nodes[0]: 1.0}

    node_set = set(nodes)
    out_totals: dict[str, float] = {}
    clean_out: dict[str, list[tuple[str, float]]] = {}
    for u in nodes:
        targets = [(v, float(w)) for v, w in (weighted_edges.get(u) or {}).items() if v in node_set and v != u and w > 0]
        clean_out[u] = targets
        out_totals[u] = sum(w for _, w in targets)

    rank = {u: 1.0 / n for u in nodes}
    teleport = (1.0 - damping) / n
    for _ in range(iterations):
        dangling = sum(rank[u] for u in nodes if out_totals[u] <= 0.0)
        base = teleport + damping * dangling / n
        updated = {u: base for u in nodes}
        for u in nodes:
            total_w = out_totals[u]
            if total_w <= 0.0:
                continue
            ru = rank[u]
            for v, w in clean_out[u]:
                updated[v] += damping * ru * (w / total_w)
        rank = updated
    return rank


def compute_category_web_features(
    store: Any,
    *,
    niche: str,
    query: str | None = None,
    backend: str = "tfidf",
) -> dict[str, dict[str, float | int | str | bool | None]]:
    """Compute per-URL graph, authority, topical focus, cluster coverage, and cannibalization features."""
    raw_versions = store.list_latest_clean_versions(niche=niche) or []
    versions = [
        v
        for v in raw_versions
        if not is_excluded_domain_or_url(_field(v, "url")) and not is_excluded_domain_or_url(_field(v, "domain"))
    ]
    if not versions:
        return {}

    urls: list[str] = []
    domains: list[str] = []
    kept_versions: list[Any] = []
    domain_pages: dict[str, list[int]] = defaultdict(list)
    url_to_idx: dict[str, int] = {}

    for v in versions:
        u = _canonicalize_url(_field(v, "url", ""))
        if not u or u in url_to_idx:
            continue
        dom = _normalize_host(_field(v, "domain")) or _normalize_host(u)
        if not dom or is_excluded_domain_or_url(dom):
            continue
        idx = len(urls)
        urls.append(u)
        domains.append(dom)
        kept_versions.append(v)
        url_to_idx[u] = idx
        canon_u = _canonicalize_url(_field(v, "canonical_url") or "")
        if canon_u and canon_u not in url_to_idx:
            url_to_idx[canon_u] = idx
        domain_pages[dom].append(idx)

    if not urls:
        return {}

    domain_meta_rows = store.list_domains(niche=niche) or []
    domain_archetypes: dict[str, str] = {}
    for drow in domain_meta_rows:
        dname = _normalize_host(_field(drow, "domain"))
        arch = _field(drow, "archetype") or _field(drow, "domain_archetype")
        if dname and arch:
            domain_archetypes[dname] = str(arch)

    raw_edges = store.list_edges(niche=niche) or []

    # Per-domain weighted internal edges for PageRank + BFS adjacency
    domain_weighted_edges: dict[str, dict[str, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    domain_adj: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    internal_body_inlinks: Counter[str] = Counter()
    internal_nav_inlinks: Counter[str] = Counter()
    internal_any_inlinks: Counter[str] = Counter()
    outgoing_counts: Counter[str] = Counter()
    cross_domain_sources: dict[str, set[str]] = defaultdict(set)
    incoming_body_anchor_list: dict[str, list[str]] = defaultdict(list)

    for edge in raw_edges:
        raw_src = _canonicalize_url(_field(edge, "source_url") or _field(edge, "source") or "")
        raw_dst = _canonicalize_url(_field(edge, "target_url") or _field(edge, "target") or _field(edge, "url") or "")
        etype = str(_field(edge, "edge_type") or "")
        anchor = " ".join(str(_field(edge, "anchor") or _field(edge, "anchor_text") or "").split())

        if not raw_dst or is_excluded_domain_or_url(raw_dst) or is_excluded_domain_or_url(raw_src):
            continue

        src_idx = url_to_idx.get(raw_src)
        dst_idx = url_to_idx.get(raw_dst)
        src = urls[src_idx] if src_idx is not None else raw_src
        dst = urls[dst_idx] if dst_idx is not None else raw_dst

        if etype in {"internal_body", "internal_nav", "cross_domain"} and src_idx is not None:
            outgoing_counts[src] += 1

        if dst_idx is None:
            continue
        dst_dom = domains[dst_idx]

        if etype in {"internal_body", "internal_nav"} and src_idx is not None:
            src_dom = domains[src_idx]
            if src_dom == dst_dom and src != dst:
                w = 3.0 if etype == "internal_body" else 1.0
                prev_w = domain_weighted_edges[dst_dom][src].get(dst, 0.0)
                if w > prev_w:
                    domain_weighted_edges[dst_dom][src][dst] = w
                domain_adj[dst_dom][src].add(dst)
                internal_any_inlinks[dst] += 1
                if etype == "internal_body":
                    internal_body_inlinks[dst] += 1
                    if anchor:
                        incoming_body_anchor_list[dst].append(anchor)
                else:
                    internal_nav_inlinks[dst] += 1

        elif etype == "cross_domain":
            src_dom = _normalize_host(_field(edge, "source_domain")) or _normalize_host(src)
            if src_dom and src_dom != dst_dom and not is_excluded_domain_or_url(src_dom):
                cross_domain_sources[dst].add(src_dom)
                if anchor:
                    incoming_body_anchor_list[dst].append(anchor)

    # 1. Weighted internal PageRank per domain
    pageranks: dict[str, float] = {}
    for dom, idxs in domain_pages.items():
        dom_urls = [urls[i] for i in idxs]
        pr_map = _weighted_domain_pagerank(dom_urls, domain_weighted_edges[dom])
        pageranks.update(pr_map)

    # 2. BFS link_depth per domain (from homepage or shallowest entry)
    link_depths: dict[str, int | None] = {}
    for dom, idxs in domain_pages.items():
        dom_urls = [urls[i] for i in idxs]
        homepages = [u for u in dom_urls if _is_homepage(u)]
        if homepages:
            roots = sorted(homepages)
        else:
            no_inlink = [u for u in dom_urls if internal_any_inlinks[u] == 0]
            pool = no_inlink if no_inlink else dom_urls
            min_depth = min(_path_depth(u) for u in pool)
            roots = sorted(u for u in pool if _path_depth(u) == min_depth)[:1]

        dist: dict[str, int] = {}
        q: deque[str] = deque()
        for r in roots:
            dist[r] = 0
            q.append(r)
        adj = domain_adj[dom]
        while q:
            cur = q.popleft()
            d_cur = dist[cur]
            for nxt in sorted(adj.get(cur, ())):
                if nxt not in dist:
                    dist[nxt] = d_cur + 1
                    q.append(nxt)
        for u in dom_urls:
            link_depths[u] = dist.get(u, None)

    # 3. Embeddings, similarity matrix, clusters, site_focus/radius, cannibalization, coverage
    texts = [_page_embed_text(kept_versions[i]) for i in range(len(urls))]
    emb = _embed_texts(texts, backend=backend)
    sim = np.clip(emb @ emb.T, -1.0, 1.0)
    clusters = _cluster_embeddings(emb)
    total_clusters = max(1, len(set(int(c) for c in clusters.tolist())))

    domain_cluster_cov: dict[str, float] = {}
    site_focus_by_idx: dict[int, float] = {}
    cannibal_by_idx: dict[int, float] = {}

    for dom, idxs in domain_pages.items():
        dom_clusters = {int(clusters[i]) for i in idxs}
        domain_cluster_cov[dom] = float(len(dom_clusters) / total_clusters)

        if len(idxs) == 1:
            i0 = idxs[0]
            site_focus_by_idx[i0] = 1.0
            cannibal_by_idx[i0] = 0.0
            continue

        centroid = emb[idxs].mean(axis=0)
        c_norm = float(np.linalg.norm(centroid))
        if c_norm > 0.0:
            centroid = centroid / c_norm

        for i in idxs:
            focus = float(np.clip(emb[i] @ centroid, 0.0, 1.0)) if c_norm > 0.0 else 0.0
            site_focus_by_idx[i] = focus
            max_other = max(float(sim[i, j]) for j in idxs if j != i)
            cannibal_by_idx[i] = float(max(0.0, min(1.0, max_other)))

    # 4. Anchor text aggregation & BM25
    anchors_joined: dict[str, str] = {}
    for u in urls:
        deduped = list(dict.fromkeys(incoming_body_anchor_list.get(u, ())))
        anchors_joined[u] = " | ".join(deduped)
    anchor_bm25 = score_anchor_bm25(query, anchors_joined) if query else {u: 0.0 for u in urls}

    # Assemble per-URL feature dictionary
    features: dict[str, dict[str, float | int | str | bool | None]] = {}
    for i, u in enumerate(urls):
        dom = domains[i]
        focus = round(site_focus_by_idx[i], 6)
        radius = round(max(0.0, 1.0 - focus), 6)
        orphan = (not _is_homepage(u)) and (internal_body_inlinks[u] == 0)
        arch = domain_archetypes.get(dom) or classify_domain_archetype(dom)
        features[u] = {
            "cat_internal_pagerank": round(float(pageranks.get(u, 0.0)), 8),
            "cat_cross_domain_inlinks": int(len(cross_domain_sources.get(u, ()))),
            "cat_anchor_bm25": round(float(anchor_bm25.get(u, 0.0)), 6),
            "incoming_body_anchors": anchors_joined[u],
            "site_focus": focus,
            "site_radius": radius,
            "category_cluster_coverage": round(float(domain_cluster_cov.get(dom, 0.0)), 6),
            "link_depth": link_depths.get(u),
            "orphan": bool(orphan),
            "cannibalization_score": round(float(cannibal_by_idx[i]), 6),
            "domain_archetype": arch,
            "cluster_id": int(clusters[i]),
            "internal_body_inlinks": int(internal_body_inlinks[u]),
            "internal_nav_inlinks": int(internal_nav_inlinks[u]),
            "outgoing_count": int(outgoing_counts[u]),
        }

    return features


__all__ = [
    "ARCHETYPES",
    "ARCHETYPE_DIRECTORY",
    "ARCHETYPE_EDITORIAL",
    "ARCHETYPE_FORUM",
    "ARCHETYPE_LOCAL_SERVICE",
    "ARCHETYPE_VENDOR",
    "DIRECTORY_DOMAINS",
    "EDITORIAL_DOMAINS",
    "FORUM_DOMAINS",
    "build_semantic_edges",
    "classify_domain_archetype",
    "compute_category_web_features",
    "crawl_category_web",
    "crawl_category_web_sync",
    "discover_domains_from_panel",
    "is_excluded_domain_or_url",
    "score_anchor_bm25",
]
