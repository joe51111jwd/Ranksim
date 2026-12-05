"""Zstd-compressed Parquet shard archive with optional Cloudflare R2 S3 sync."""

from __future__ import annotations

import hashlib
import os
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from aeo.crawl.urls import domain_of
from aeo.ranksim.hygiene import assert_not_excluded, canonicalize_url
from aeo.ranksim.web_store import WebStore, decompress_html

try:
    import boto3  # type: ignore[import-untyped]
except ImportError:
    boto3 = None  # type: ignore[assignment]

DEFAULT_MAX_SHARD_BYTES = 80 * 1024 * 1024  # 80 MiB target (stays in 50-100 MB range)

HTML_SHARD_SCHEMA = pa.schema(
    [
        pa.field("url", pa.string()),
        pa.field("canonical_url", pa.string()),
        pa.field("domain", pa.string()),
        pa.field("niche", pa.string()),
        pa.field("captured_at", pa.string()),
        pa.field("html_source", pa.string()),
        pa.field("raw_html_sha256", pa.string()),
        pa.field("raw_html", pa.string()),
    ]
)

_SAFE_SEGMENT_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def _safe_segment(value: str, fallback: str) -> str:
    cleaned = _SAFE_SEGMENT_RE.sub("_", (value or "").strip()).strip("._")
    return cleaned or fallback


def _parse_s3_uri(uri: str) -> tuple[str, str]:
    if not uri.startswith("s3://"):
        raise ValueError(f"Expected s3:// URI, got {uri!r}")
    rest = uri[len("s3://") :]
    if "/" not in rest:
        raise ValueError(f"Malformed s3:// URI missing key: {uri!r}")
    bucket, key = rest.split("/", 1)
    if not bucket or not key:
        raise ValueError(f"Malformed s3:// URI: {uri!r}")
    return bucket, key


@dataclass
class R2Config:
    bucket: str = field(default_factory=lambda: os.environ.get("RANKSIM_R2_BUCKET", "").strip())
    endpoint: str = field(default_factory=lambda: os.environ.get("RANKSIM_R2_ENDPOINT", "").strip())
    access_key_id: str = field(default_factory=lambda: os.environ.get("RANKSIM_R2_ACCESS_KEY_ID", "").strip())
    secret_access_key: str = field(default_factory=lambda: os.environ.get("RANKSIM_R2_SECRET_ACCESS_KEY", "").strip())
    local_mirror_dir: Path = Path("data/r2_shards")
    max_shard_bytes: int = DEFAULT_MAX_SHARD_BYTES

    def __post_init__(self) -> None:
        self.local_mirror_dir = Path(self.local_mirror_dir)
        self.max_shard_bytes = max(1, int(self.max_shard_bytes))

    @property
    def endpoint_url(self) -> str:
        return self.endpoint

    @property
    def is_configured(self) -> bool:
        return bool(self.bucket and self.endpoint and self.access_key_id and self.secret_access_key)

    @classmethod
    def from_env(
        cls,
        *,
        local_mirror_dir: str | Path | None = None,
        max_shard_bytes: int = DEFAULT_MAX_SHARD_BYTES,
    ) -> R2Config:
        return cls(
            bucket=os.environ.get("RANKSIM_R2_BUCKET", "").strip(),
            endpoint=os.environ.get("RANKSIM_R2_ENDPOINT", "").strip(),
            access_key_id=os.environ.get("RANKSIM_R2_ACCESS_KEY_ID", "").strip(),
            secret_access_key=os.environ.get("RANKSIM_R2_SECRET_ACCESS_KEY", "").strip(),
            local_mirror_dir=Path(local_mirror_dir) if local_mirror_dir is not None else Path("data/r2_shards"),
            max_shard_bytes=max_shard_bytes,
        )


class R2Archive:
    """Packs HTML captures into zstd-compressed Parquet shards and syncs to Cloudflare R2."""

    def __init__(self, config: R2Config | None = None, *, s3_client: Any = None) -> None:
        self.config = config if config is not None else R2Config.from_env()
        self._injected_s3_client = s3_client

    def _s3_client(self) -> Any:
        if self._injected_s3_client is not None:
            return self._injected_s3_client
        if boto3 is None:
            raise RuntimeError("boto3 is required to interact with Cloudflare R2")
        return boto3.client(
            "s3",
            endpoint_url=self.config.endpoint or None,
            aws_access_key_id=self.config.access_key_id or None,
            aws_secret_access_key=self.config.secret_access_key or None,
            region_name="auto",
        )

    def _can_upload(self) -> bool:
        if self._injected_s3_client is not None:
            return bool(self.config.bucket or True)
        return self.config.is_configured

    def _normalize_record(self, rec: dict[str, Any], default_niche: str, default_date: str) -> dict[str, str]:
        url = str(rec.get("url") or "")
        assert_not_excluded(url)
        raw_canon = str(rec.get("canonical_url") or "")
        if not raw_canon and url:
            try:
                raw_canon = canonicalize_url(url)
            except ValueError:
                raw_canon = url
        assert_not_excluded(raw_canon)
        domain = str(rec.get("domain") or (domain_of(raw_canon or url) if (raw_canon or url) else ""))
        assert_not_excluded(domain)

        raw_html = str(rec.get("raw_html") or "")
        raw_sha = str(rec.get("raw_html_sha256") or "")
        if not raw_sha:
            raw_sha = hashlib.sha256(raw_html.encode("utf-8", errors="replace")).hexdigest()

        return {
            "url": url,
            "canonical_url": raw_canon,
            "domain": domain,
            "niche": str(rec.get("niche") or default_niche),
            "captured_at": str(rec.get("captured_at") or default_date),
            "html_source": str(rec.get("html_source") or "live_crawl"),
            "raw_html_sha256": raw_sha,
            "raw_html": raw_html,
        }

    def write_shard(
        self,
        records: Sequence[dict[str, Any]],
        *,
        niche: str,
        snapshot_date: str,
        shard_index: int = 1,
        upload: bool = True,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        safe_niche = _safe_segment(niche, "default")
        safe_date = _safe_segment(snapshot_date[:10] if snapshot_date else "", "unknown")
        key = f"html/{safe_niche}/{safe_date}/shard-{int(shard_index):04d}.parquet"
        bucket_label = self.config.bucket or "local"
        shard_uri = f"s3://{bucket_label}/{key}"
        local_path = self.config.local_mirror_dir / key
        local_path.parent.mkdir(parents=True, exist_ok=True)

        normalized = [self._normalize_record(rec, niche, snapshot_date) for rec in records]
        raw_bytes = sum(len(item["raw_html"].encode("utf-8", errors="replace")) for item in normalized)

        columns = {
            field.name: [item[field.name] for item in normalized]
            for field in HTML_SHARD_SCHEMA
        }
        table = pa.table(columns, schema=HTML_SHARD_SCHEMA)
        pq.write_table(table, str(local_path), compression="zstd")

        parquet_bytes = local_path.read_bytes()
        compressed_bytes = len(parquet_bytes)
        sha256_hex = hashlib.sha256(parquet_bytes).hexdigest()

        uploaded = False
        if upload and not dry_run and self._can_upload() and normalized:
            client = self._s3_client()
            client.put_object(
                Bucket=bucket_label,
                Key=key,
                Body=parquet_bytes,
                ContentType="application/octet-stream",
            )
            uploaded = True

        return {
            "shard_uri": shard_uri,
            "local_path": str(local_path),
            "niche": niche,
            "snapshot_date": safe_date,
            "row_count": len(normalized),
            "compressed_bytes": compressed_bytes,
            "raw_bytes": raw_bytes,
            "sha256": sha256_hex,
            "uploaded": uploaded,
            "uploaded_at": datetime.now(timezone.utc).isoformat() if uploaded else "",
        }

    def sync_store_versions_to_r2(
        self,
        store: WebStore,
        *,
        niche: str | None = None,
        batch_size: int = 1000,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        pending = store.pending_r2_versions(niche=niche)
        if not pending:
            return {
                "dry_run": dry_run,
                "pending_rows": 0,
                "planned_shards": 0,
                "synced_rows": 0,
                "shards_written": 0,
                "uploaded_shards": 0,
                "raw_bytes": 0,
                "shards": [],
            }

        grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for row in pending:
            row_niche = str(row.get("niche") or "default")
            snap_date = str(row.get("captured_at") or "")[:10] or "unknown"
            grouped[(row_niche, snap_date)].append(row)

        chunks: list[tuple[str, str, list[tuple[int, dict[str, Any], int]]]] = []
        total_raw_bytes = 0
        effective_batch = max(1, int(batch_size))

        for (grp_niche, snap_date), rows in sorted(grouped.items()):
            current_chunk: list[tuple[int, dict[str, Any], int]] = []
            current_bytes = 0
            for row in rows:
                raw_html = decompress_html(row["raw_html_zstd"])
                row_bytes = len(raw_html.encode("utf-8", errors="replace"))
                total_raw_bytes += row_bytes
                record = {
                    "url": row["url"],
                    "canonical_url": row["canonical_url"],
                    "domain": row["domain"],
                    "niche": grp_niche,
                    "captured_at": row["captured_at"],
                    "html_source": row["html_source"] or "live_crawl",
                    "raw_html_sha256": row["raw_html_sha256"] or "",
                    "raw_html": raw_html,
                }
                if current_chunk and (
                    len(current_chunk) >= effective_batch
                    or current_bytes + row_bytes > self.config.max_shard_bytes
                ):
                    chunks.append((grp_niche, snap_date, current_chunk))
                    current_chunk = []
                    current_bytes = 0
                current_chunk.append((int(row["id"]), record, row_bytes))
                current_bytes += row_bytes
            if current_chunk:
                chunks.append((grp_niche, snap_date, current_chunk))

        if dry_run:
            planned = [
                {
                    "niche": grp_niche,
                    "snapshot_date": snap_date,
                    "row_count": len(chunk),
                    "raw_bytes": sum(item[2] for item in chunk),
                }
                for grp_niche, snap_date, chunk in chunks
            ]
            return {
                "dry_run": True,
                "pending_rows": len(pending),
                "planned_shards": len(chunks),
                "synced_rows": 0,
                "shards_written": 0,
                "uploaded_shards": 0,
                "raw_bytes": total_raw_bytes,
                "shards": planned,
            }

        shard_indices: dict[tuple[str, str], int] = {}
        written_shards: list[dict[str, Any]] = []
        synced_rows = 0
        uploaded_shards = 0
        should_upload = self._can_upload()

        for grp_niche, snap_date, chunk in chunks:
            key = (grp_niche, snap_date)
            if key not in shard_indices:
                shard_indices[key] = store.next_shard_index(grp_niche, snap_date)
            idx = shard_indices[key]
            shard_indices[key] = idx + 1

            records = [item[1] for item in chunk]
            meta = self.write_shard(
                records,
                niche=grp_niche,
                snapshot_date=snap_date,
                shard_index=idx,
                upload=should_upload,
                dry_run=False,
            )
            store.record_r2_shard(meta)
            updates = [(version_id, meta["shard_uri"], offset) for offset, (version_id, _rec, _b) in enumerate(chunk)]
            store.mark_versions_archived(updates)

            synced_rows += len(chunk)
            if meta["uploaded"]:
                uploaded_shards += 1
            written_shards.append(meta)

        return {
            "dry_run": False,
            "pending_rows": len(pending),
            "planned_shards": len(chunks),
            "synced_rows": synced_rows,
            "shards_written": len(written_shards),
            "uploaded_shards": uploaded_shards,
            "raw_bytes": total_raw_bytes,
            "shards": written_shards,
        }

    def read_html_from_shard(self, shard_uri_or_path: str | Path, row_offset: int) -> dict[str, Any]:
        target = str(shard_uri_or_path)
        table: pa.Table
        if target.startswith("s3://"):
            bucket, key = _parse_s3_uri(target)
            local_mirror = self.config.local_mirror_dir / key
            if local_mirror.is_file():
                table = pq.read_table(str(local_mirror))
            else:
                client = self._s3_client()
                response = client.get_object(Bucket=bucket, Key=key)
                data = response["Body"].read()
                table = pq.read_table(pa.BufferReader(data))
        else:
            local_path = Path(shard_uri_or_path)
            if not local_path.is_file():
                raise FileNotFoundError(f"Shard not found: {local_path}")
            table = pq.read_table(str(local_path))

        if row_offset < 0 or row_offset >= table.num_rows:
            raise IndexError(f"row_offset {row_offset} out of range for shard with {table.num_rows} rows")
        return table.slice(row_offset, 1).to_pylist()[0]
