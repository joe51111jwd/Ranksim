"""Thread-safe SQLite store for category web snapshots, link graph, domains, edits, and R2 shards."""

from __future__ import annotations

import json
import sqlite3
import threading
import zlib
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from aeo.crawl.urls import domain_of
from aeo.ranksim.forecast.config import EXCLUDED_SITES
from aeo.ranksim.hygiene import CleanHtmlResult, ExtractedLink, _extract_host, canonicalize_url, registered_domain

try:
    import zstandard as zstd  # type: ignore[import-untyped]
except ImportError:
    zstd = None  # type: ignore[assignment]

_ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS web_page_versions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  url TEXT NOT NULL,
  canonical_url TEXT NOT NULL,
  domain TEXT NOT NULL,
  niche TEXT NOT NULL,
  snapshot_id TEXT NOT NULL,
  captured_at TEXT NOT NULL,
  http_status INTEGER,
  html_source TEXT,
  html_age_days REAL,
  quarantine_status TEXT NOT NULL,
  quarantine_reason TEXT,
  r2_shard_uri TEXT,
  shard_row_offset INTEGER,
  raw_html_zstd BLOB,
  raw_html_sha256 TEXT,
  main_text_sha256 TEXT,
  simhash64 TEXT,
  title TEXT,
  h1 TEXT,
  headings_text TEXT,
  main_text TEXT,
  word_count INTEGER,
  table_count INTEGER,
  has_faq INTEGER,
  schema_types_json TEXT,
  internal_link_count INTEGER,
  external_link_count INTEGER,
  etag TEXT,
  last_modified TEXT
);

CREATE INDEX IF NOT EXISTS idx_wpv_url ON web_page_versions(url, id);
CREATE INDEX IF NOT EXISTS idx_wpv_canon ON web_page_versions(canonical_url, id);
CREATE INDEX IF NOT EXISTS idx_wpv_niche_status ON web_page_versions(niche, quarantine_status);
CREATE INDEX IF NOT EXISTS idx_wpv_domain ON web_page_versions(domain);
CREATE INDEX IF NOT EXISTS idx_wpv_r2 ON web_page_versions(r2_shard_uri);

CREATE TABLE IF NOT EXISTS web_edges (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  snapshot_id TEXT NOT NULL,
  niche TEXT NOT NULL,
  source_url TEXT NOT NULL,
  target_url TEXT NOT NULL,
  source_domain TEXT NOT NULL,
  target_domain TEXT NOT NULL,
  edge_type TEXT NOT NULL,
  anchor_text TEXT,
  weight REAL DEFAULT 1.0
);

CREATE INDEX IF NOT EXISTS idx_edges_niche_type ON web_edges(niche, edge_type);
CREATE INDEX IF NOT EXISTS idx_edges_source ON web_edges(snapshot_id, niche, source_url);
CREATE INDEX IF NOT EXISTS idx_edges_target ON web_edges(target_url);
CREATE INDEX IF NOT EXISTS idx_edges_target_dom ON web_edges(target_domain);

CREATE TABLE IF NOT EXISTS web_domains (
  domain TEXT PRIMARY KEY,
  niche TEXT,
  archetype TEXT,
  cc_release TEXT,
  cc_pagerank REAL,
  cc_hc_rank INTEGER,
  crux_rank INTEGER,
  tranco_rank INTEGER,
  dfs_backlink_rank REAL,
  dfs_updated_at TEXT,
  updated_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_domains_niche ON web_domains(niche);

CREATE TABLE IF NOT EXISTS edit_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  url TEXT NOT NULL,
  domain TEXT NOT NULL,
  search TEXT,
  niche TEXT,
  source TEXT,
  before_version_id INTEGER REFERENCES web_page_versions(id),
  after_version_id INTEGER REFERENCES web_page_versions(id),
  t1_date TEXT,
  edit_detected_date TEXT,
  t2_date TEXT,
  t3_28d_date TEXT,
  rank_before REAL,
  rank_after REAL,
  rank_after_28d REAL,
  rank_delta REAL,
  domain_median_delta REAL,
  in_core_update_window INTEGER DEFAULT 0,
  is_control INTEGER DEFAULT 0,
  diff_features_json TEXT,
  edit_category TEXT,
  summary TEXT,
  created_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_edits_niche ON edit_events(niche);
CREATE INDEX IF NOT EXISTS idx_edits_url ON edit_events(url);

CREATE TABLE IF NOT EXISTS r2_shards (
  shard_uri TEXT PRIMARY KEY,
  niche TEXT,
  snapshot_date TEXT,
  row_count INTEGER,
  compressed_bytes INTEGER,
  raw_bytes INTEGER,
  sha256 TEXT,
  uploaded_at TEXT
);
"""

_DOMAIN_COLUMNS: frozenset[str] = frozenset(
    {
        "niche",
        "archetype",
        "cc_release",
        "cc_pagerank",
        "cc_hc_rank",
        "crux_rank",
        "tranco_rank",
        "dfs_backlink_rank",
        "dfs_updated_at",
        "updated_at",
    }
)


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_excluded(value: str | None) -> bool:
    host = _extract_host(value)
    if not host:
        return False
    reg = registered_domain(host)
    for excluded in EXCLUDED_SITES:
        excl = _extract_host(excluded)
        if not excl:
            continue
        if host == excl or host.endswith("." + excl) or reg == excl:
            return True
    return False


def _assert_not_excluded(value: str | None) -> None:
    if _is_excluded(value):
        raise ValueError(f"excluded client site: {value}")


def compress_html(raw_html: str) -> bytes:
    """Compress raw HTML with zstandard when installed, falling back to zlib."""
    payload = raw_html.encode("utf-8", errors="replace")
    if zstd is not None:
        compressor = zstd.ZstdCompressor(level=6)
        return compressor.compress(payload)
    return zlib.compress(payload, level=6)


def decompress_html(blob: bytes) -> str:
    """Decompress raw HTML compressed by compress_html (auto-detects zstd vs zlib)."""
    if not blob:
        return ""
    if blob.startswith(_ZSTD_MAGIC):
        if zstd is None:
            raise RuntimeError("zstandard is required to decompress zstd-encoded HTML")
        decompressor = zstd.ZstdDecompressor()
        return decompressor.decompress(blob).decode("utf-8", errors="replace")
    return zlib.decompress(blob).decode("utf-8", errors="replace")


def _safe_canonical(url: str) -> str:
    try:
        return canonicalize_url(url)
    except ValueError:
        return (url or "").strip()


def _row_to_version(row: sqlite3.Row) -> dict[str, Any]:
    out = dict(row)
    raw_schemas = out.get("schema_types_json")
    try:
        out["schema_types"] = json.loads(raw_schemas) if raw_schemas else []
    except json.JSONDecodeError:
        out["schema_types"] = []
    out["has_faq"] = bool(out.get("has_faq"))
    return out


def _row_to_edit(row: sqlite3.Row) -> dict[str, Any]:
    out = dict(row)
    raw_diff = out.get("diff_features_json")
    try:
        out["diff_features"] = json.loads(raw_diff) if raw_diff else {}
    except json.JSONDecodeError:
        out["diff_features"] = {}
    out["in_core_update_window"] = bool(out.get("in_core_update_window"))
    out["is_control"] = bool(out.get("is_control"))
    return out


class WebStore:
    """SQLite-backed append-only store for the category web and edit engine."""

    def __init__(self, db_path: str | Path = Path("data/category_web.db")) -> None:
        self._is_memory = str(db_path) == ":memory:"
        self.db_path = Path(db_path) if not self._is_memory else Path(":memory:")
        if not self._is_memory:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            ":memory:" if self._is_memory else str(self.db_path),
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA busy_timeout = 5000")
            if not self._is_memory:
                self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.executescript(SCHEMA_SQL)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> WebStore:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def insert_page_version(
        self,
        result: CleanHtmlResult,
        *,
        niche: str,
        snapshot_id: str,
        captured_at: str | None = None,
        fetched_at: str | None = None,
        html_source: str = "live_crawl",
        html_age_days: float = 0.0,
        raw_html: str | None = None,
        r2_shard_uri: str | None = None,
        shard_row_offset: int | None = None,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> int:
        _assert_not_excluded(result.url)
        _assert_not_excluded(result.canonical_url)
        _assert_not_excluded(result.domain)

        effective_captured_at = captured_at or fetched_at or _utcnow_iso()
        canon_url = _safe_canonical(result.canonical_url or result.url)
        domain = (result.domain or domain_of(canon_url)).strip().lower().removeprefix("www.")
        _assert_not_excluded(domain)

        compressed_blob: bytes | None = None
        if raw_html is not None and r2_shard_uri is None:
            compressed_blob = compress_html(raw_html)

        schema_json = json.dumps(list(result.schema_types or []), ensure_ascii=False)

        with self._lock, self._conn:
            cursor = self._conn.execute(
                """
                INSERT INTO web_page_versions (
                  url, canonical_url, domain, niche, snapshot_id, captured_at,
                  http_status, html_source, html_age_days, quarantine_status,
                  quarantine_reason, r2_shard_uri, shard_row_offset, raw_html_zstd,
                  raw_html_sha256, main_text_sha256, simhash64, title, h1,
                  headings_text, main_text, word_count, table_count, has_faq,
                  schema_types_json, internal_link_count, external_link_count,
                  etag, last_modified
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    result.url,
                    canon_url,
                    domain,
                    niche,
                    snapshot_id,
                    effective_captured_at,
                    int(result.http_status),
                    html_source,
                    float(html_age_days),
                    result.quarantine_status,
                    result.quarantine_reason,
                    r2_shard_uri,
                    shard_row_offset,
                    compressed_blob,
                    result.raw_html_sha256,
                    result.main_text_sha256,
                    result.simhash64,
                    result.title,
                    result.h1,
                    result.headings_text,
                    result.main_text,
                    int(result.word_count),
                    int(result.table_count),
                    1 if result.has_faq else 0,
                    schema_json,
                    int(result.internal_link_count),
                    int(result.external_link_count),
                    etag,
                    last_modified,
                ),
            )
            assert cursor.lastrowid is not None
            return int(cursor.lastrowid)

    def latest_version(self, url: str, *, clean_only: bool = True) -> dict[str, Any] | None:
        canon = _safe_canonical(url)
        clauses = ["(url = ? OR url = ? OR canonical_url = ? OR canonical_url = ?)"]
        params: list[Any] = [url, canon, url, canon]
        if clean_only:
            clauses.append("quarantine_status = 'clean'")
        sql = (
            "SELECT * FROM web_page_versions WHERE "
            + " AND ".join(clauses)
            + " ORDER BY captured_at DESC, id DESC LIMIT 1"
        )
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
        return _row_to_version(row) if row is not None else None

    def previous_clean_version(self, url: str, before_id: int) -> dict[str, Any] | None:
        canon = _safe_canonical(url)
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM web_page_versions
                WHERE (url = ? OR url = ? OR canonical_url = ? OR canonical_url = ?)
                  AND quarantine_status = 'clean'
                  AND id < ?
                ORDER BY captured_at DESC, id DESC
                LIMIT 1
                """,
                (url, canon, url, canon, int(before_id)),
            ).fetchone()
        return _row_to_version(row) if row is not None else None

    def get_version(self, version_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM web_page_versions WHERE id = ?",
                (int(version_id),),
            ).fetchone()
        return _row_to_version(row) if row is not None else None

    def list_latest_clean_versions(self, niche: str | None = None) -> list[dict[str, Any]]:
        params: list[Any] = []
        where = "WHERE quarantine_status = 'clean'"
        if niche is not None:
            where += " AND niche = ?"
            params.append(niche)
        sql = f"""
        SELECT * FROM (
          SELECT *,
                 ROW_NUMBER() OVER (
                   PARTITION BY canonical_url
                   ORDER BY captured_at DESC, id DESC
                 ) AS _rn
          FROM web_page_versions
          {where}
        )
        WHERE _rn = 1
        ORDER BY id ASC
        """
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            item = _row_to_version(row)
            item.pop("_rn", None)
            results.append(item)
        return results

    def _normalize_edges(
        self,
        edges: Sequence[dict[str, Any] | ExtractedLink],
        *,
        default_source_url: str | None = None,
    ) -> list[tuple[str, str, str, str, str, str, float]]:
        normalized: list[tuple[str, str, str, str, str, str, float]] = []
        if default_source_url is not None:
            _assert_not_excluded(default_source_url)
            _assert_not_excluded(domain_of(default_source_url))

        for edge in edges:
            if isinstance(edge, ExtractedLink):
                src_url = default_source_url or ""
                tgt_url = edge.url
                src_dom = domain_of(src_url) if src_url else ""
                tgt_dom = edge.domain or domain_of(tgt_url)
                edge_type = edge.edge_type
                anchor = edge.anchor
                weight = 1.0
            else:
                src_url = str(edge.get("source_url") or default_source_url or "")
                tgt_url = str(edge.get("target_url") or edge.get("url") or "")
                src_dom = str(edge.get("source_domain") or (domain_of(src_url) if src_url else ""))
                tgt_dom = str(edge.get("target_domain") or edge.get("domain") or (domain_of(tgt_url) if tgt_url else ""))
                edge_type = str(edge.get("edge_type") or "cross_domain")
                anchor = str(edge.get("anchor_text") if edge.get("anchor_text") is not None else (edge.get("anchor") or ""))
                weight = float(edge.get("weight") if edge.get("weight") is not None else 1.0)

            _assert_not_excluded(src_url)
            _assert_not_excluded(tgt_url)
            _assert_not_excluded(src_dom)
            _assert_not_excluded(tgt_dom)

            normalized.append((src_url, tgt_url, src_dom, tgt_dom, edge_type, anchor, weight))
        return normalized

    def insert_edges(self, snapshot_id: str, niche: str, edges: Sequence[dict[str, Any] | ExtractedLink]) -> int:
        rows = self._normalize_edges(edges)
        if not rows:
            return 0
        payload = [
            (snapshot_id, niche, src_url, tgt_url, src_dom, tgt_dom, edge_type, anchor, weight)
            for src_url, tgt_url, src_dom, tgt_dom, edge_type, anchor, weight in rows
        ]
        with self._lock, self._conn:
            self._conn.executemany(
                """
                INSERT INTO web_edges (
                  snapshot_id, niche, source_url, target_url,
                  source_domain, target_domain, edge_type, anchor_text, weight
                ) VALUES (?,?,?,?,?,?,?,?,?)
                """,
                payload,
            )
        return len(payload)

    def replace_edges_for_source(
        self,
        snapshot_id: str,
        niche: str,
        source_url: str,
        edges: Sequence[dict[str, Any] | ExtractedLink],
    ) -> int:
        _assert_not_excluded(source_url)
        _assert_not_excluded(domain_of(source_url))
        rows = self._normalize_edges(edges, default_source_url=source_url)
        payload = [
            (snapshot_id, niche, src_url, tgt_url, src_dom, tgt_dom, edge_type, anchor, weight)
            for src_url, tgt_url, src_dom, tgt_dom, edge_type, anchor, weight in rows
        ]
        with self._lock, self._conn:
            self._conn.execute(
                "DELETE FROM web_edges WHERE snapshot_id = ? AND niche = ? AND source_url = ?",
                (snapshot_id, niche, source_url),
            )
            if payload:
                self._conn.executemany(
                    """
                    INSERT INTO web_edges (
                      snapshot_id, niche, source_url, target_url,
                      source_domain, target_domain, edge_type, anchor_text, weight
                    ) VALUES (?,?,?,?,?,?,?,?,?)
                    """,
                    payload,
                )
        return len(payload)

    def list_edges(self, niche: str | None = None, edge_types: Sequence[str] | None = None) -> list[dict[str, Any]]:
        if edge_types is not None and len(edge_types) == 0:
            return []
        clauses: list[str] = []
        params: list[Any] = []
        if niche is not None:
            clauses.append("niche = ?")
            params.append(niche)
        if edge_types is not None:
            placeholders = ",".join("?" for _ in edge_types)
            clauses.append(f"edge_type IN ({placeholders})")
            params.extend(edge_types)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM web_edges {where} ORDER BY id ASC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def upsert_domain(self, domain: str, **fields: Any) -> None:
        _assert_not_excluded(domain)
        norm_domain = _extract_host(domain)
        if not norm_domain:
            raise ValueError(f"Invalid domain: {domain!r}")
        _assert_not_excluded(norm_domain)

        unknown = set(fields.keys()) - _DOMAIN_COLUMNS
        if unknown:
            raise ValueError(f"Unknown web_domains columns: {sorted(unknown)}")

        payload = dict(fields)
        payload.setdefault("updated_at", _utcnow_iso())

        cols = ["domain", *payload.keys()]
        placeholders = ",".join("?" for _ in cols)
        updates = ", ".join(f"{col} = excluded.{col}" for col in payload.keys())
        sql = (
            f"INSERT INTO web_domains ({', '.join(cols)}) VALUES ({placeholders}) "
            f"ON CONFLICT(domain) DO UPDATE SET {updates}"
        )
        values = [norm_domain, *payload.values()]
        with self._lock, self._conn:
            self._conn.execute(sql, values)

    def list_domains(self, niche: str | None = None) -> list[dict[str, Any]]:
        params: list[Any] = []
        where = ""
        if niche is not None:
            where = "WHERE niche = ?"
            params.append(niche)
        with self._lock:
            rows = self._conn.execute(f"SELECT * FROM web_domains {where} ORDER BY domain ASC", params).fetchall()
        return [dict(row) for row in rows]

    def insert_edit_event(self, event: dict[str, Any]) -> int:
        url = str(event.get("url") or "")
        domain = str(event.get("domain") or (domain_of(url) if url else ""))
        _assert_not_excluded(url)
        _assert_not_excluded(domain)

        diff_json = event.get("diff_features_json")
        if diff_json is None:
            diff_val = event.get("diff_features")
            diff_json = json.dumps(diff_val if diff_val is not None else {}, ensure_ascii=False)
        elif not isinstance(diff_json, str):
            diff_json = json.dumps(diff_json, ensure_ascii=False)

        created_at = str(event.get("created_at") or _utcnow_iso())

        with self._lock, self._conn:
            cursor = self._conn.execute(
                """
                INSERT INTO edit_events (
                  url, domain, search, niche, source,
                  before_version_id, after_version_id,
                  t1_date, edit_detected_date, t2_date, t3_28d_date,
                  rank_before, rank_after, rank_after_28d, rank_delta,
                  domain_median_delta, in_core_update_window, is_control,
                  diff_features_json, edit_category, summary, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    url,
                    domain,
                    event.get("search"),
                    event.get("niche"),
                    event.get("source"),
                    event.get("before_version_id"),
                    event.get("after_version_id"),
                    event.get("t1_date"),
                    event.get("edit_detected_date"),
                    event.get("t2_date"),
                    event.get("t3_28d_date"),
                    event.get("rank_before"),
                    event.get("rank_after"),
                    event.get("rank_after_28d"),
                    event.get("rank_delta"),
                    event.get("domain_median_delta"),
                    1 if event.get("in_core_update_window") else 0,
                    1 if event.get("is_control") else 0,
                    diff_json,
                    event.get("edit_category"),
                    event.get("summary"),
                    created_at,
                ),
            )
            assert cursor.lastrowid is not None
            return int(cursor.lastrowid)

    def update_edit_event_followup(
        self,
        event_id: int,
        *,
        rank_after: float | None = None,
        rank_after_28d: float | None = None,
        t3_28d_date: str | None = None,
    ) -> None:
        sets: list[str] = []
        params: list[Any] = []
        if rank_after is not None:
            sets.append("rank_after = ?")
            params.append(float(rank_after))
        if rank_after_28d is not None:
            sets.append("rank_after_28d = ?")
            params.append(float(rank_after_28d))
        if t3_28d_date is not None:
            sets.append("t3_28d_date = ?")
            params.append(t3_28d_date)
        if not sets:
            return
        params.append(int(event_id))
        sql = f"UPDATE edit_events SET {', '.join(sets)} WHERE id = ?"
        with self._lock, self._conn:
            self._conn.execute(sql, params)

    def list_edit_events(self, niche: str | None = None, clean_only: bool = False) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if niche is not None:
            clauses.append("e.niche = ?")
            params.append(niche)
        if clean_only:
            clauses.append("COALESCE(e.in_core_update_window, 0) = 0")
            clauses.append("(e.before_version_id IS NULL OR bv.quarantine_status = 'clean')")
            clauses.append("(e.after_version_id IS NULL OR av.quarantine_status = 'clean')")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
        SELECT e.*
        FROM edit_events e
        LEFT JOIN web_page_versions bv ON bv.id = e.before_version_id
        LEFT JOIN web_page_versions av ON av.id = e.after_version_id
        {where}
        ORDER BY e.id ASC
        """
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [_row_to_edit(row) for row in rows]

    def record_r2_shard(self, shard: dict[str, Any]) -> None:
        uploaded_at = shard.get("uploaded_at")
        if uploaded_at is None:
            uploaded_at = _utcnow_iso() if shard.get("uploaded", True) else ""
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO r2_shards (
                  shard_uri, niche, snapshot_date, row_count,
                  compressed_bytes, raw_bytes, sha256, uploaded_at
                ) VALUES (?,?,?,?,?,?,?,?)
                ON CONFLICT(shard_uri) DO UPDATE SET
                  niche = excluded.niche,
                  snapshot_date = excluded.snapshot_date,
                  row_count = excluded.row_count,
                  compressed_bytes = excluded.compressed_bytes,
                  raw_bytes = excluded.raw_bytes,
                  sha256 = excluded.sha256,
                  uploaded_at = excluded.uploaded_at
                """,
                (
                    str(shard["shard_uri"]),
                    shard.get("niche"),
                    shard.get("snapshot_date"),
                    int(shard.get("row_count") or 0),
                    int(shard.get("compressed_bytes") or 0),
                    int(shard.get("raw_bytes") or 0),
                    shard.get("sha256"),
                    uploaded_at,
                ),
            )

    def pending_r2_versions(self, niche: str | None = None) -> list[dict[str, Any]]:
        clauses = ["raw_html_zstd IS NOT NULL", "r2_shard_uri IS NULL"]
        params: list[Any] = []
        if niche is not None:
            clauses.append("niche = ?")
            params.append(niche)
        sql = (
            "SELECT id, url, canonical_url, domain, niche, captured_at, html_source, raw_html_sha256, raw_html_zstd "
            f"FROM web_page_versions WHERE {' AND '.join(clauses)} "
            "ORDER BY niche ASC, substr(captured_at, 1, 10) ASC, id ASC"
        )
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def next_shard_index(self, niche: str, snapshot_date: str) -> int:
        with self._lock:
            rows = self._conn.execute(
                "SELECT shard_uri FROM r2_shards WHERE niche = ? AND snapshot_date = ?",
                (niche, snapshot_date),
            ).fetchall()
        max_idx = 0
        for row in rows:
            uri = str(row["shard_uri"] or "")
            stem = uri.rsplit("/", 1)[-1]
            if stem.startswith("shard-") and stem.endswith(".parquet"):
                num_part = stem[len("shard-") : -len(".parquet")]
                if num_part.isdigit():
                    max_idx = max(max_idx, int(num_part))
                    continue
            max_idx += 1
        return max_idx + 1

    def mark_versions_archived(self, updates: Sequence[tuple[int, str, int]]) -> None:
        if not updates:
            return
        payload = [(shard_uri, int(offset), int(version_id)) for version_id, shard_uri, offset in updates]
        with self._lock, self._conn:
            self._conn.executemany(
                """
                UPDATE web_page_versions
                SET r2_shard_uri = ?, shard_row_offset = ?, raw_html_zstd = NULL
                WHERE id = ?
                """,
                payload,
            )

    def stats(self, niche: str | None = None) -> dict[str, Any]:
        params = (niche,) if niche is not None else ()
        niche_filter = "WHERE niche = ?" if niche is not None else ""
        with self._lock:
            pv_total = int(
                self._conn.execute(f"SELECT COUNT(*) FROM web_page_versions {niche_filter}", params).fetchone()[0]
            )
            q_rows = self._conn.execute(
                f"SELECT quarantine_status, COUNT(*) AS c FROM web_page_versions {niche_filter} GROUP BY quarantine_status",
                params,
            ).fetchall()
            quarantine_counts = {str(r["quarantine_status"]): int(r["c"]) for r in q_rows}
            unique_urls = int(
                self._conn.execute(
                    f"SELECT COUNT(DISTINCT canonical_url) FROM web_page_versions {niche_filter}",
                    params,
                ).fetchone()[0]
            )
            clean_where = "WHERE quarantine_status = 'clean'" + (" AND niche = ?" if niche is not None else "")
            unique_clean_urls = int(
                self._conn.execute(
                    f"SELECT COUNT(DISTINCT canonical_url) FROM web_page_versions {clean_where}",
                    params,
                ).fetchone()[0]
            )
            pending_where = "WHERE raw_html_zstd IS NOT NULL AND r2_shard_uri IS NULL" + (
                " AND niche = ?" if niche is not None else ""
            )
            inline_pending = int(
                self._conn.execute(f"SELECT COUNT(*) FROM web_page_versions {pending_where}", params).fetchone()[0]
            )
            edges_total = int(
                self._conn.execute(f"SELECT COUNT(*) FROM web_edges {niche_filter}", params).fetchone()[0]
            )
            domains_total = int(
                self._conn.execute(f"SELECT COUNT(*) FROM web_domains {niche_filter}", params).fetchone()[0]
            )
            edits_total = int(
                self._conn.execute(f"SELECT COUNT(*) FROM edit_events {niche_filter}", params).fetchone()[0]
            )
            shards_total = int(
                self._conn.execute(f"SELECT COUNT(*) FROM r2_shards {niche_filter}", params).fetchone()[0]
            )
        return {
            "niche": niche,
            "page_versions": pv_total,
            "clean_versions": quarantine_counts.get("clean", 0),
            "quarantine_counts": quarantine_counts,
            "unique_urls": unique_urls,
            "unique_clean_urls": unique_clean_urls,
            "edges": edges_total,
            "domains": domains_total,
            "edit_events": edits_total,
            "r2_shards": shards_total,
            "inline_html_pending_r2": inline_pending,
        }
