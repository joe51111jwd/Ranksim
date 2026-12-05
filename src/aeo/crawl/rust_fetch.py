"""Optional bridge to the compiled ``ranksim-crawl`` Rust async crawler binary.

Locates ``ranksim-crawl`` via ``RANKSIM_CRAWLER_BIN``, the workspace release
build at ``rust/target/release/ranksim-crawl``, or ``PATH`` and falls back to
``aeo.crawl.fetch.Crawler`` in ``fetch_urls_auto`` when unavailable or disabled
via ``RANKSIM_DISABLE_RUST=1``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any


def _rust_disabled() -> bool:
    flag = os.environ.get("RANKSIM_DISABLE_RUST", "").strip().lower()
    return flag in {"1", "true", "yes", "on"}


def _is_executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def find_rust_crawler() -> Path | None:
    """Locate the compiled ``ranksim-crawl`` binary, or return ``None``."""
    env_bin = os.environ.get("RANKSIM_CRAWLER_BIN", "").strip()
    if env_bin:
        candidate = Path(env_bin).expanduser()
        if _is_executable(candidate):
            return candidate

    repo_root = Path(__file__).resolve().parents[3]
    release_bin = repo_root / "rust" / "target" / "release" / "ranksim-crawl"
    if _is_executable(release_bin):
        return release_bin

    which_bin = shutil.which("ranksim-crawl")
    if which_bin:
        candidate = Path(which_bin)
        if _is_executable(candidate):
            return candidate

    return None


def rust_crawler_available() -> bool:
    """Return ``True`` when the compiled Rust crawler is enabled and available."""
    if _rust_disabled():
        return False
    return find_rust_crawler() is not None


def fetch_urls_rust(
    urls: list[str],
    *,
    user_agent: str,
    concurrency: int = 16,
    delay_seconds: float = 0.25,
    timeout: float = 20.0,
    allow_private: bool = False,
    respect_robots: bool = True,
    extract: bool = False,
    max_bytes: int = 2_000_000,
    omit_html: bool = False,
) -> list[dict[str, Any]]:
    """Fetch a batch of URLs using the compiled ``ranksim-crawl`` CLI binary."""
    binary = find_rust_crawler()
    if binary is None:
        raise RuntimeError(
            "ranksim-crawl binary not found; build it or set RANKSIM_CRAWLER_BIN."
        )

    cleaned_urls = [str(url).strip() for url in urls if str(url).strip()]
    if not cleaned_urls:
        return []

    delay_ms = max(0, round(float(delay_seconds) * 1000.0))
    timeout_secs = max(1, round(float(timeout)))
    cmd = [
        str(binary),
        "--concurrency",
        str(max(1, int(concurrency))),
        "--delay-ms",
        str(delay_ms),
        "--timeout-secs",
        str(timeout_secs),
        "--max-bytes",
        str(max(1, int(max_bytes))),
        "--user-agent",
        user_agent,
    ]
    if allow_private:
        cmd.append("--allow-private")
    if not respect_robots:
        cmd.append("--no-robots")
    if extract:
        cmd.append("--extract")
    if omit_html:
        cmd.append("--omit-html")

    proc = subprocess.run(
        cmd,
        input="\n".join(cleaned_urls) + "\n",
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(
            f"ranksim-crawl exited with status {proc.returncode}: {detail}"
        )

    records: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            item = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Invalid JSONL output from ranksim-crawl: {exc}") from exc
        if not isinstance(item, dict):
            raise RuntimeError("Expected JSON object records from ranksim-crawl")
        records.append(item)
    return records


def fetch_urls_auto(
    urls: list[str],
    *,
    user_agent: str,
    concurrency: int = 16,
    delay_seconds: float = 0.25,
    timeout: float = 20.0,
    allow_private: bool = False,
    respect_robots: bool = True,
    extract: bool = False,
    max_bytes: int = 2_000_000,
    omit_html: bool = False,
) -> list[dict[str, Any]]:
    """Fetch URLs with ``ranksim-crawl`` when built, falling back to Python ``Crawler``."""
    if rust_crawler_available():
        return fetch_urls_rust(
            urls,
            user_agent=user_agent,
            concurrency=concurrency,
            delay_seconds=delay_seconds,
            timeout=timeout,
            allow_private=allow_private,
            respect_robots=respect_robots,
            extract=extract,
            max_bytes=max_bytes,
            omit_html=omit_html,
        )

    cleaned_urls = [str(url).strip() for url in urls if str(url).strip()]
    if not cleaned_urls:
        return []

    from aeo.crawl.fetch import Crawler
    from aeo.errors import UnsafeURL

    class _NoRobotsCrawler(Crawler):
        def _allowed(self, url: str) -> tuple[bool, str]:
            return True, "skipped"

    crawler_cls = Crawler if respect_robots else _NoRobotsCrawler
    crawler = crawler_cls(
        user_agent=user_agent,
        delay_seconds=delay_seconds,
        allow_private=allow_private,
        timeout=timeout,
    )
    records: list[dict[str, Any]] = []
    try:
        for raw_url in cleaned_urls:
            started = time.perf_counter()
            try:
                fetched = crawler.fetch(raw_url)
            except UnsafeURL as exc:
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                records.append(
                    {
                        "url": raw_url,
                        "final_url": raw_url,
                        "status_code": 0,
                        "html": "",
                        "error": str(exc),
                        "blocked": True,
                        "robots_status": "skipped",
                        "content_type": "",
                        "fetch_ms": elapsed_ms,
                        "extracted": None,
                    }
                )
                continue

            elapsed_ms = (time.perf_counter() - started) * 1000.0
            html = fetched.html
            extracted_payload: dict[str, Any] | None = None
            if (
                extract
                and not fetched.blocked
                and not fetched.error
                and fetched.status_code < 400
                and html
            ):
                from aeo.crawl.extract import extract_html

                extracted_payload = asdict(
                    extract_html(html, fetched.final_url or fetched.url)
                )

            if omit_html:
                html = ""

            records.append(
                {
                    "url": fetched.url,
                    "final_url": fetched.final_url,
                    "status_code": fetched.status_code,
                    "html": html,
                    "error": fetched.error,
                    "blocked": fetched.blocked,
                    "robots_status": fetched.robots_status,
                    "content_type": fetched.content_type,
                    "fetch_ms": elapsed_ms,
                    "extracted": extracted_payload,
                }
            )
    finally:
        crawler.close()
    return records
