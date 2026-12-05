"""Causal web archive fetcher & differ: Common Crawl first, Wayback fallback for misses.

Fast blitz order:
1. Query Common Crawl CDX in parallel (no 20 req/min limit) and fetch exact WARC byte ranges.
2. Fall back to Wayback Machine CDX + ``id_`` raw capture fetches ONLY for Common Crawl misses,
   enforcing a strict <= 20 req/min rate limiter (min_interval_seconds = 3.0) and a descriptive
   User-Agent.

Both captures must satisfy strict causal bracketing:
  ``t1_date - max_before_lookback_days <= before.captured_date <= t1_date``
  ``t1_date < after.captured_date <= t2_date``
and both fetched HTML payloads must pass ``aeo.ranksim.hygiene.clean_and_classify_html``.
"""

from __future__ import annotations

import gzip
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Callable, Iterable, Sequence

import httpx

from aeo.ranksim.forecast.asof import as_date
from aeo.ranksim.hygiene import (
    CleanHtmlResult,
    clean_and_classify_html,
    is_excluded_site,
)

CC_CDX_BASE = "https://index.commoncrawl.org"
CC_DATA_BASE = "https://data.commoncrawl.org"
WAYBACK_CDX_URL = "https://web.archive.org/cdx/search/cdx"
WAYBACK_RAW_FMT = "https://web.archive.org/web/{timestamp}id_/{url}"
WAYBACK_USER_AGENT = "RanksimResearchBot/1.0 (+https://github.com/joe51111jwd/Ranksim)"
CC_USER_AGENT = WAYBACK_USER_AGENT
WAYBACK_MIN_INTERVAL_SECONDS = 3.0  # <= 20 requests/minute

_CHARSET_RE = re.compile(r"charset\s*=\s*['\"]?([A-Za-z0-9._-]+)", re.I)


@dataclass(frozen=True)
class ArchiveCapture:
    """One indexed web archive capture from Common Crawl or Wayback Machine."""

    source: str  # "common_crawl" or "wayback_id"
    timestamp: str  # YYYYMMDDHHMMSS
    captured_date: str  # YYYY-MM-DD
    url: str
    digest: str
    filename: str | None = None
    offset: int | None = None
    length: int | None = None


@dataclass
class ArchivePair:
    """Clean, causally bracketed (before, after) HTML captures for a single URL transition."""

    before: ArchiveCapture
    after: ArchiveCapture
    before_html: str
    after_html: str
    before_clean: CleanHtmlResult
    after_clean: CleanHtmlResult
    no_edit: bool


class RateLimiter:
    """Thread-safe minimum-interval rate limiter."""

    def __init__(
        self,
        min_interval_seconds: float = WAYBACK_MIN_INTERVAL_SECONDS,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.min_interval_seconds = max(0.0, float(min_interval_seconds))
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._last_ts: float | None = None

    def acquire(self) -> None:
        with self._lock:
            if self.min_interval_seconds > 0.0 and self._last_ts is not None:
                elapsed = self._clock() - self._last_ts
                remaining = self.min_interval_seconds - elapsed
                if remaining > 0.0:
                    self._sleep(remaining)
            self._last_ts = self._clock()


def _parse_timestamp_date(timestamp: str, captured_date: str = "") -> date | None:
    if captured_date:
        try:
            return as_date(captured_date)
        except ValueError:
            pass
    digits = "".join(ch for ch in str(timestamp or "") if ch.isdigit())
    if len(digits) >= 8:
        try:
            return date(int(digits[:4]), int(digits[4:6]), int(digits[6:8]))
        except ValueError:
            return None
    return None


def _capture_date_str(timestamp: str) -> str | None:
    d = _parse_timestamp_date(timestamp)
    return d.isoformat() if d is not None else None


def wayback_raw_url(timestamp: str, original_url: str) -> str:
    """Construct the mandatory Wayback ``id_`` raw capture URL (no toolbar rewriting)."""
    ts = str(timestamp or "").strip()
    if len(ts) != 14 or not ts.isdigit():
        raise ValueError(f"Expected 14-digit Wayback timestamp, got {timestamp!r}")
    url = str(original_url or "").strip()
    if not url:
        raise ValueError("original_url must be non-empty")
    built = WAYBACK_RAW_FMT.format(timestamp=ts, url=url)
    if f"/web/{ts}id_/" not in built:  # pragma: no cover
        raise AssertionError("Wayback fetch URL must include id_/")
    return built


def _first_header_split(blob: bytes) -> tuple[bytes, bytes] | None:
    idx_crlf = blob.find(b"\r\n\r\n")
    idx_lf = blob.find(b"\n\n")
    if idx_crlf >= 0 and (idx_lf < 0 or idx_crlf <= idx_lf):
        return blob[:idx_crlf], blob[idx_crlf + 4 :]
    if idx_lf >= 0:
        return blob[:idx_lf], blob[idx_lf + 2 :]
    return None


def extract_html_from_warc_record(raw_bytes: bytes) -> str:
    """Decompress a gzip WARC record (if gzipped) and strip WARC + HTTP headers cleanly."""
    if not raw_bytes:
        return ""
    data = raw_bytes
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)

    # Strip WARC header block if present
    stripped = data.lstrip(b"\r\n")
    if stripped.startswith(b"WARC/"):
        split = _first_header_split(stripped)
        if split is not None:
            data = split[1]

    # Strip HTTP response header block if present
    charset: str | None = None
    stripped_http = data.lstrip(b"\r\n")
    if stripped_http.startswith(b"HTTP/"):
        split = _first_header_split(stripped_http)
        if split is not None:
            http_head, body = split
            for line in http_head.splitlines():
                low = line.lower()
                if low.startswith(b"content-type:"):
                    ctype = line.partition(b":")[2].decode("latin-1", errors="replace")
                    match = _CHARSET_RE.search(ctype)
                    if match:
                        charset = match.group(1).strip()
                    break
            data = body

    # Handle optionally gzip-encoded HTTP body inside WARC
    if data[:2] == b"\x1f\x8b":
        try:
            data = gzip.decompress(data)
        except OSError:
            pass

    # Strip WARC record trailing blank lines (\r\n\r\n or \n\n) if present
    if data.endswith(b"\r\n\r\n"):
        data = data[:-4]
    elif data.endswith(b"\n\n"):
        data = data[:-2]

    try:
        return data.decode(charset or "utf-8", errors="replace")
    except LookupError:
        return data.decode("utf-8", errors="replace")


def select_causal_pair(
    captures: Sequence[ArchiveCapture],
    t1_date: str,
    t2_date: str,
    max_before_lookback_days: int = 90,
) -> tuple[ArchiveCapture, ArchiveCapture, bool] | None:
    """Select strict causal (before, after, no_edit) pair from capture metadata.

    - ``before``: latest capture in ``[t1_date - max_before_lookback_days, t1_date]``.
    - ``after``: latest capture in ``(t1_date, t2_date]`` (strictly <= t2_date).
    - ``no_edit``: True when ``before.digest`` and ``after.digest`` are non-empty and equal.
    """
    t1 = as_date(t1_date)
    t2 = as_date(t2_date)
    if t2 <= t1:
        return None
    min_before = t1 - timedelta(days=max_before_lookback_days)

    before_cands: list[tuple[date, str, int, ArchiveCapture]] = []
    after_cands: list[tuple[date, str, int, ArchiveCapture]] = []

    for cap in captures:
        c_date = _parse_timestamp_date(cap.timestamp, cap.captured_date)
        if c_date is None:
            continue
        source_pref = 1 if cap.source == "common_crawl" else 0
        key = (c_date, str(cap.timestamp or ""), source_pref, cap)
        if min_before <= c_date <= t1:
            before_cands.append(key)
        elif t1 < c_date <= t2:
            after_cands.append(key)

    if not before_cands or not after_cands:
        return None

    before_cands.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    after_cands.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)

    before = before_cands[0][3]
    after = after_cands[0][3]
    no_edit = bool(before.digest and after.digest and before.digest == after.digest)
    return before, after, no_edit


class CommonCrawlClient:
    """Parallel Common Crawl CDX + WARC range reader (no 20 req/min artificial cap)."""

    def __init__(
        self,
        *,
        http: httpx.Client | None = None,
        crawl_ids: Sequence[str] | None = None,
        cdx_base: str = CC_CDX_BASE,
        warc_base: str = CC_DATA_BASE,
        max_workers: int = 8,
        timeout: float = 30.0,
    ) -> None:
        self._owns_http = http is None
        self.http = http or httpx.Client(
            timeout=httpx.Timeout(timeout),
            follow_redirects=True,
            headers={"User-Agent": CC_USER_AGENT},
        )
        self.crawl_ids: list[str] | None = list(crawl_ids) if crawl_ids is not None else None
        self.cdx_base = cdx_base.rstrip("/")
        self.warc_base = warc_base.rstrip("/")
        self.max_workers = max(1, int(max_workers))
        self._collinfo_cache: list[dict] | None = None
        self._lock = threading.Lock()

    def close(self) -> None:
        if self._owns_http:
            self.http.close()

    def discover_crawls(self, start_date: str | None = None, end_date: str | None = None) -> list[str]:
        if self.crawl_ids is not None:
            return list(self.crawl_ids)
        with self._lock:
            if self._collinfo_cache is None:
                resp = self.http.get(f"{self.cdx_base}/collinfo.json")
                resp.raise_for_status()
                payload = resp.json()
                self._collinfo_cache = payload if isinstance(payload, list) else []
            entries = list(self._collinfo_cache)

        if start_date is None or end_date is None:
            return [str(e["id"]) for e in entries if isinstance(e, dict) and e.get("id")][:6]

        lo = as_date(start_date) - timedelta(days=14)
        hi = as_date(end_date) + timedelta(days=14)
        matched: list[str] = []
        for entry in entries:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            try:
                c_from = as_date(str(entry.get("from") or ""))
                c_to = as_date(str(entry.get("to") or ""))
            except ValueError:
                continue
            if c_from <= hi and c_to >= lo:
                matched.append(str(entry["id"]))
        return matched

    def query_crawl_cdx(self, crawl_id: str, url: str) -> list[ArchiveCapture]:
        endpoint = f"{self.cdx_base}/{crawl_id}-index"
        params = [
            ("url", url),
            ("output", "json"),
            ("filter", "status:200"),
            ("filter", "mime:text/html"),
        ]
        try:
            resp = self.http.get(endpoint, params=params)
        except httpx.HTTPError:
            return []
        if resp.status_code == 404 or resp.status_code >= 400:
            return []

        captures: list[ArchiveCapture] = []
        for line in resp.text.splitlines():
            text = line.strip()
            if not text:
                continue
            try:
                row = json.loads(text)
            except json.JSONDecodeError:
                continue
            if not isinstance(row, dict):
                continue
            ts = str(row.get("timestamp") or "").strip()
            cdate = _capture_date_str(ts)
            filename = str(row.get("filename") or "").strip()
            if not cdate or not filename:
                continue
            try:
                offset = int(row["offset"])
                length = int(row["length"])
            except (KeyError, TypeError, ValueError):
                continue
            if offset < 0 or length <= 0:
                continue
            captures.append(
                ArchiveCapture(
                    source="common_crawl",
                    timestamp=ts,
                    captured_date=cdate,
                    url=str(row.get("url") or url),
                    digest=str(row.get("digest") or ""),
                    filename=filename,
                    offset=offset,
                    length=length,
                )
            )
        return captures

    def query_cdx(
        self,
        url: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[ArchiveCapture]:
        if is_excluded_site(url):
            return []
        crawls = self.discover_crawls(start_date, end_date)
        if not crawls:
            return []
        out: list[ArchiveCapture] = []
        if len(crawls) == 1 or self.max_workers <= 1:
            for cid in crawls:
                out.extend(self.query_crawl_cdx(cid, url))
        else:
            workers = min(self.max_workers, len(crawls))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for batch in pool.map(lambda cid: self.query_crawl_cdx(cid, url), crawls):
                    out.extend(batch)
        return out

    def fetch_html_with_status(self, capture: ArchiveCapture) -> tuple[int, str]:
        if not capture.filename or capture.offset is None or capture.length is None:
            raise ValueError("Common Crawl capture requires filename, offset, and length")
        warc_url = f"{self.warc_base}/{capture.filename.lstrip('/')}"
        start = int(capture.offset)
        end = start + int(capture.length) - 1
        resp = self.http.get(warc_url, headers={"Range": f"bytes={start}-{end}"})
        if resp.status_code >= 400:
            return resp.status_code, ""
        raw = resp.content
        if resp.status_code == 200 and len(raw) > capture.length and start + capture.length <= len(raw):
            raw = raw[start : start + capture.length]
        try:
            html = extract_html_from_warc_record(raw)
        except (OSError, ValueError):
            return 500, ""
        return 200, html

    def fetch_html(self, capture: ArchiveCapture) -> str:
        status, html = self.fetch_html_with_status(capture)
        return html if status == 200 else ""


class WaybackClient:
    """Polite Wayback Machine CDX + ``id_`` capture client (<= 20 req/min)."""

    def __init__(
        self,
        *,
        http: httpx.Client | None = None,
        min_interval_seconds: float = WAYBACK_MIN_INTERVAL_SECONDS,
        user_agent: str = WAYBACK_USER_AGENT,
        cdx_url: str = WAYBACK_CDX_URL,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        timeout: float = 30.0,
    ) -> None:
        self._owns_http = http is None
        self.user_agent = user_agent
        self.cdx_url = cdx_url
        self.rate_limiter = RateLimiter(
            min_interval_seconds=min_interval_seconds,
            clock=clock,
            sleep=sleep,
        )
        self.http = http or httpx.Client(
            timeout=httpx.Timeout(timeout),
            follow_redirects=True,
            headers={"User-Agent": user_agent},
        )

    def close(self) -> None:
        if self._owns_http:
            self.http.close()

    def query_cdx(self, url: str, start_date: str, end_date: str) -> list[ArchiveCapture]:
        if is_excluded_site(url):
            return []
        start_ymd = as_date(start_date).strftime("%Y%m%d")
        end_ymd = as_date(end_date).strftime("%Y%m%d")
        params = [
            ("url", url),
            ("output", "json"),
            ("fl", "timestamp,original,statuscode,mimetype,digest,length"),
            ("filter", "statuscode:200"),
            ("filter", "mimetype:text/html"),
            ("collapse", "digest"),
            ("from", start_ymd),
            ("to", end_ymd),
        ]
        self.rate_limiter.acquire()
        try:
            resp = self.http.get(
                self.cdx_url,
                params=params,
                headers={"User-Agent": self.user_agent},
            )
        except httpx.HTTPError:
            return []
        if resp.status_code != 200 or not resp.text.strip():
            return []
        try:
            payload = resp.json()
        except ValueError:
            return []
        if not isinstance(payload, list) or not payload:
            return []

        header = payload[0] if isinstance(payload[0], list) else None
        fields = ["timestamp", "original", "statuscode", "mimetype", "digest", "length"]
        rows = payload
        if header and "timestamp" in [str(c) for c in header]:
            fields = [str(c) for c in header]
            rows = payload[1:]

        captures: list[ArchiveCapture] = []
        for row in rows:
            if not isinstance(row, list) or len(row) != len(fields):
                continue
            item = dict(zip(fields, row))
            ts = str(item.get("timestamp") or "").strip()
            cdate = _capture_date_str(ts)
            if len(ts) != 14 or not ts.isdigit() or not cdate:
                continue
            if str(item.get("statuscode") or "200") != "200":
                continue
            mime = str(item.get("mimetype") or "").lower()
            if mime and "html" not in mime:
                continue
            length_raw = item.get("length")
            try:
                length_val = int(length_raw) if length_raw not in (None, "", "-") else None
            except (TypeError, ValueError):
                length_val = None
            captures.append(
                ArchiveCapture(
                    source="wayback_id",
                    timestamp=ts,
                    captured_date=cdate,
                    url=str(item.get("original") or url),
                    digest=str(item.get("digest") or ""),
                    filename=None,
                    offset=None,
                    length=length_val,
                )
            )
        return captures

    def fetch_html_with_status(self, capture: ArchiveCapture) -> tuple[int, str]:
        raw_url = wayback_raw_url(capture.timestamp, capture.url)
        self.rate_limiter.acquire()
        try:
            resp = self.http.get(
                raw_url,
                headers={"User-Agent": self.user_agent},
            )
        except httpx.HTTPError:
            return 500, ""
        return resp.status_code, resp.text if resp.status_code == 200 else ""

    def fetch_html(self, capture: ArchiveCapture) -> str:
        status, html = self.fetch_html_with_status(capture)
        return html if status == 200 else ""


def _resolve_clean_pair_from_pool(
    captures: Sequence[ArchiveCapture],
    t1_date: str,
    t2_date: str,
    *,
    max_before_lookback_days: int,
    fetch_memo: dict[tuple[str, str, str], tuple[str, CleanHtmlResult] | None],
    cc_client: CommonCrawlClient | None,
    wayback_client: WaybackClient | None,
    cleaner: Callable[[str, str, int], CleanHtmlResult],
) -> ArchivePair | None:
    t1 = as_date(t1_date)
    t2 = as_date(t2_date)
    if t2 <= t1:
        return None
    min_before = t1 - timedelta(days=max_before_lookback_days)

    before_cands: list[tuple[date, str, int, ArchiveCapture]] = []
    after_cands: list[tuple[date, str, int, ArchiveCapture]] = []
    for cap in captures:
        c_date = _parse_timestamp_date(cap.timestamp, cap.captured_date)
        if c_date is None:
            continue
        pref = 1 if cap.source == "common_crawl" else 0
        key = (c_date, str(cap.timestamp or ""), pref, cap)
        if min_before <= c_date <= t1:
            before_cands.append(key)
        elif t1 < c_date <= t2:
            after_cands.append(key)

    if not before_cands or not after_cands:
        return None

    before_cands.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    after_cands.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)

    def _fetch_clean(cap: ArchiveCapture) -> tuple[str, CleanHtmlResult] | None:
        memo_key = (cap.source, cap.timestamp, cap.url)
        if memo_key in fetch_memo:
            return fetch_memo[memo_key]
        status = 500
        html = ""
        if cap.source == "common_crawl" and cc_client is not None:
            status, html = cc_client.fetch_html_with_status(cap)
        elif cap.source == "wayback_id" and wayback_client is not None:
            status, html = wayback_client.fetch_html_with_status(cap)
        else:
            fetch_memo[memo_key] = None
            return None
        clean = cleaner(cap.url, html, status)
        result = (html, clean) if clean.is_clean else None
        fetch_memo[memo_key] = result
        return result

    chosen_before: tuple[ArchiveCapture, str, CleanHtmlResult] | None = None
    for _, _, _, cap in before_cands:
        res = _fetch_clean(cap)
        if res is not None:
            chosen_before = (cap, res[0], res[1])
            break
    if chosen_before is None:
        return None

    chosen_after: tuple[ArchiveCapture, str, CleanHtmlResult] | None = None
    for _, _, _, cap in after_cands:
        res = _fetch_clean(cap)
        if res is not None:
            chosen_after = (cap, res[0], res[1])
            break
    if chosen_after is None:
        return None

    b_cap, b_html, b_clean = chosen_before
    a_cap, a_html, a_clean = chosen_after
    no_edit = bool(b_cap.digest and a_cap.digest and b_cap.digest == a_cap.digest)
    return ArchivePair(
        before=b_cap,
        after=a_cap,
        before_html=b_html,
        after_html=a_html,
        before_clean=b_clean,
        after_clean=a_clean,
        no_edit=no_edit,
    )


_UNSET: Any = object()


def fetch_archive_pair(
    url: str,
    t1_date: str,
    t2_date: str,
    *,
    cc_client: CommonCrawlClient | None = _UNSET,
    wayback_client: WaybackClient | None = _UNSET,
    cleaner: Callable[[str, str, int], CleanHtmlResult] = clean_and_classify_html,
    max_before_lookback_days: int = 90,
) -> ArchivePair | None:
    """Fetch a clean causal (before, after) pair: Common Crawl first, Wayback only for misses."""
    if is_excluded_site(url):
        return None
    t1 = as_date(t1_date)
    t2 = as_date(t2_date)
    if t2 <= t1:
        return None

    owns_cc = cc_client is _UNSET
    owns_wb = wayback_client is _UNSET
    cc = CommonCrawlClient() if owns_cc else cc_client
    wb = WaybackClient() if owns_wb else wayback_client
    try:
        lookback_start = (t1 - timedelta(days=max_before_lookback_days)).isoformat()
        fetch_memo: dict[tuple[str, str, str], tuple[str, CleanHtmlResult] | None] = {}

        cc_captures: list[ArchiveCapture] = []
        if cc is not None:
            cc_captures = cc.query_cdx(url, lookback_start, t2_date)
            pair = _resolve_clean_pair_from_pool(
                cc_captures,
                t1_date,
                t2_date,
                max_before_lookback_days=max_before_lookback_days,
                fetch_memo=fetch_memo,
                cc_client=cc,
                wayback_client=wb,
                cleaner=cleaner,
            )
            if pair is not None:
                return pair

        if wb is None:
            return None

        wb_captures = wb.query_cdx(url, lookback_start, t2_date)
        if not wb_captures:
            return None

        combined = [*cc_captures, *wb_captures]
        return _resolve_clean_pair_from_pool(
            combined,
            t1_date,
            t2_date,
            max_before_lookback_days=max_before_lookback_days,
            fetch_memo=fetch_memo,
            cc_client=cc,
            wayback_client=wb,
            cleaner=cleaner,
        )
    finally:
        if owns_cc and cc is not None:
            cc.close()
        if owns_wb and wb is not None:
            wb.close()


def fetch_archive_pairs_batch(
    items: Sequence[tuple[str, str, str]],
    *,
    cc_client: CommonCrawlClient | None = _UNSET,
    wayback_client: WaybackClient | None = _UNSET,
    cleaner: Callable[[str, str, int], CleanHtmlResult] = clean_and_classify_html,
    max_workers: int = 8,
    max_before_lookback_days: int = 90,
) -> list[ArchivePair | None]:
    """Blitz-fetch (before, after) archive pairs: parallel Common Crawl first, Wayback ONLY for misses."""
    if not items:
        return []

    owns_cc = cc_client is _UNSET
    owns_wb = wayback_client is _UNSET
    cc = CommonCrawlClient(max_workers=max_workers) if owns_cc else cc_client
    wb = WaybackClient() if owns_wb else wayback_client
    try:
        results: list[ArchivePair | None] = [None] * len(items)
        cc_pools: list[list[ArchiveCapture]] = [[] for _ in items]
        memos: list[dict[tuple[str, str, str], tuple[str, CleanHtmlResult] | None]] = [
            {} for _ in items
        ]

        def _run_cc(idx: int) -> tuple[int, list[ArchiveCapture], ArchivePair | None]:
            url, t1_date, t2_date = items[idx]
            if is_excluded_site(url) or cc is None:
                return idx, [], None
            t1 = as_date(t1_date)
            t2 = as_date(t2_date)
            if t2 <= t1:
                return idx, [], None
            lookback_start = (t1 - timedelta(days=max_before_lookback_days)).isoformat()
            caps = cc.query_cdx(url, lookback_start, t2_date)
            pair = _resolve_clean_pair_from_pool(
                caps,
                t1_date,
                t2_date,
                max_before_lookback_days=max_before_lookback_days,
                fetch_memo=memos[idx],
                cc_client=cc,
                wayback_client=wb,
                cleaner=cleaner,
            )
            return idx, caps, pair

        if cc is not None:
            if max_workers <= 1 or len(items) <= 1:
                cc_outcomes = [_run_cc(i) for i in range(len(items))]
            else:
                with ThreadPoolExecutor(max_workers=min(max_workers, len(items))) as pool:
                    cc_outcomes = list(pool.map(_run_cc, range(len(items))))
            for idx, caps, pair in cc_outcomes:
                cc_pools[idx] = caps
                results[idx] = pair

        if wb is not None:
            for idx, (url, t1_date, t2_date) in enumerate(items):
                if results[idx] is not None or is_excluded_site(url):
                    continue
                t1 = as_date(t1_date)
                t2 = as_date(t2_date)
                if t2 <= t1:
                    continue
                lookback_start = (t1 - timedelta(days=max_before_lookback_days)).isoformat()
                wb_caps = wb.query_cdx(url, lookback_start, t2_date)
                if not wb_caps:
                    continue
                combined = [*cc_pools[idx], *wb_caps]
                results[idx] = _resolve_clean_pair_from_pool(
                    combined,
                    t1_date,
                    t2_date,
                    max_before_lookback_days=max_before_lookback_days,
                    fetch_memo=memos[idx],
                    cc_client=cc,
                    wayback_client=wb,
                    cleaner=cleaner,
                )

        return results
    finally:
        if owns_cc and cc is not None:
            cc.close()
        if owns_wb and wb is not None:
            wb.close()
