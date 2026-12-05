"""Read an unpublished site's HTML and associate each page with its launch URL."""

from __future__ import annotations

import csv
import io
import os
import stat
import zipfile
import zlib
from collections.abc import Callable, Iterable
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup, SoupStrainer

from aeo.config import Settings
from aeo.crawl.fetch import Crawler
from aeo.crawl.urls import assert_safe_url, domain_of, normalize_url, same_site
from aeo.errors import UnsafeURL
from aeo.ranksim.project import clean_site, loose_key

MAX_PAGES = 200
MAX_PAGE_BYTES = 5 * 1024 * 1024
MAX_BUNDLE_BYTES = 32 * 1024 * 1024
MAX_ENTRIES = 10000
_HTML = {".html", ".htm"}


class BundleError(ValueError):
    """The input could not be read as a set of launch pages."""


def _url(value: str) -> str:
    try:
        if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 or c == "\\" for c in value):
            raise ValueError("Expected a URL without whitespace or backslashes")
        if urlsplit(value).username is not None:
            raise ValueError("Credentials are not allowed in a URL")
        return normalize_url(value, keep_trailing_slash=True)
    except ValueError as exc:
        raise BundleError(f"Invalid page URL. {exc}") from exc


def _belongs(url: str, origin: str) -> bool:
    return same_site(url, origin) or domain_of(url).endswith("." + domain_of(origin))


def validate_pages(pages: Iterable[tuple[str, str]], site: str) -> list[tuple[str, str]]:
    """Validate all supplied pages before returning any, preserving input order."""
    origin = "https://" + clean_site(site)
    result: list[tuple[str, str]] = []
    seen: set[str] = set()
    total = 0
    for item in pages:
        if len(result) >= MAX_PAGES:
            raise BundleError(f"A site submission can contain up to {MAX_PAGES} pages.")
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise BundleError("Each page needs its launch URL and HTML.")
        url, html = item
        url = _url(url)
        if not _belongs(url, origin):
            raise BundleError(f"The launch URL must belong to {site}: {url}")
        key = loose_key(url)
        if key in seen:
            raise BundleError(f"Duplicate launch URL: {url}")
        if not isinstance(html, str) or not html.strip() or "\x00" in html:
            raise BundleError(f"Expected nonempty HTML text for {url}")
        try:
            length = len(html.encode("utf-8"))
        except UnicodeError as exc:
            raise BundleError(f"Invalid UTF-8 text for {url}") from exc
        if length > MAX_PAGE_BYTES or total + length > MAX_BUNDLE_BYTES:
            raise BundleError("HTML exceeds the 5 MiB per page or 32 MiB per submission limit.")
        seen.add(key)
        result.append((url, html))
        total += length
    if not result:
        raise BundleError("The site submission contains no HTML pages.")
    return result


def _member(name: str) -> str:
    parts = name.split("/")
    if (not name or "\\" in name or ":" in parts[0] or any(p in {"", ".", ".."} for p in parts)
            or any(ord(c) < 32 for c in name)):
        raise BundleError(f"Invalid path in site bundle: {name!r}")
    return name


def _ignored(name: str) -> bool:
    return any(p.startswith(".") or p == "__MACOSX" for p in name.split("/"))


def _canonical(html: str, base: str) -> str:
    links = BeautifulSoup(html, "lxml", parse_only=SoupStrainer("link"))
    for link in links.find_all("link", href=True):
        if "canonical" in [str(rel).lower() for rel in link.get("rel", [])]:
            return _url(urljoin(base, str(link["href"]).strip()))
    return base


def _decode(raw: bytes, label: str) -> str:
    if len(raw) > MAX_PAGE_BYTES:
        raise BundleError(f"File exceeds 5 MiB: {label}")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise BundleError(f"Expected UTF-8 text in {label}") from exc


def _bundle(names: set[str], read: Callable[[str], bytes], site: str) -> list[tuple[str, str]]:
    files = sorted(PurePosixPath(p) for p in names if not _ignored(p))
    manifests = [p for p in files if p.name == "manifest.csv"]
    html_files = [p for p in files if p.suffix.lower() in _HTML]
    if len(manifests) > 1:
        raise BundleError("The bundle contains multiple manifest.csv files.")
    if manifests:
        manifest = manifests[0]
        rows = csv.DictReader(io.StringIO(_decode(read(str(manifest)), str(manifest))), strict=True)
        if not rows.fieldnames or not {"url", "file"} <= set(rows.fieldnames):
            raise BundleError("manifest.csv needs url and file columns.")

        def declared():
            for row in rows:
                name = str(manifest.parent / _member((row["file"] or "").strip()))
                if name not in names or PurePosixPath(name).suffix.lower() not in _HTML:
                    raise BundleError(f"Missing or invalid HTML file on manifest row {rows.line_num}: {name}")
                yield (row["url"] or "").strip(), _decode(read(name), name)

        try:
            return validate_pages(declared(), site)
        except csv.Error as exc:
            raise BundleError(f"Invalid manifest CSV on row {rows.line_num}: {exc}") from exc
    origin = "https://" + clean_site(site)
    wrapper = None
    if html_files:
        first = html_files[0].parts[0]
        if first in {"public", "dist", "build", "out"} and all(p.parts[0] == first for p in html_files):
            wrapper = first

    def inferred():
        for path in html_files:
            relative = path.relative_to(wrapper) if wrapper else path
            url_path = "/" + quote(relative.as_posix(), safe="/")
            if relative.name.lower() in {"index.html", "index.htm"}:
                url_path = url_path.rsplit("/", 1)[0] + "/"
            html = _decode(read(str(path)), str(path))
            yield _canonical(html, origin + url_path), html

    return validate_pages(inferred(), site)


def read_site_zip(data: bytes, site: str) -> list[tuple[str, str]]:
    if len(data) > MAX_BUNDLE_BYTES:
        raise BundleError("The ZIP exceeds 32 MiB.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ENTRIES:
                raise BundleError(f"A ZIP may contain up to {MAX_ENTRIES} entries.")
            names: set[str] = set()
            for info in entries:
                name = _member(info.filename.removesuffix("/"))
                mode = stat.S_IFMT(info.external_attr >> 16)
                if mode not in {0, stat.S_IFREG, stat.S_IFDIR} or info.flag_bits & 1:
                    raise BundleError(f"Unsupported ZIP entry: {name}")
                if not info.is_dir():
                    if name in names:
                        raise BundleError(f"Duplicate ZIP entry: {name}")
                    names.add(name)

            def read(name: str) -> bytes:
                if archive.getinfo(name).file_size > MAX_PAGE_BYTES:
                    raise BundleError(f"File exceeds 5 MiB: {name}")
                with archive.open(name) as stream:
                    return stream.read(MAX_PAGE_BYTES + 1)

            return _bundle(names, read, site)
    except (zipfile.BadZipFile, OSError, EOFError, NotImplementedError, zlib.error) as exc:
        raise BundleError(f"Unreadable site ZIP: {exc}") from exc


def read_site_path(path: str | Path, site: str, *, url: str | None = None) -> list[tuple[str, str]]:
    path = Path(path)
    try:
        if path.is_symlink():
            raise BundleError("Use the actual site directory or file.")
        if path.is_file():
            if path.suffix.lower() == ".zip" and url is None:
                with path.open("rb") as stream:
                    return read_site_zip(stream.read(MAX_BUNDLE_BYTES + 1), site)
            if path.suffix.lower() not in _HTML or not url:
                raise BundleError("For a single HTML file, supply its launch URL with --url.")
            with path.open("rb") as stream:
                return validate_pages([(url, _decode(stream.read(MAX_PAGE_BYTES + 1), str(path)))], site)
        if not path.is_dir() or url:
            raise BundleError("Expected a site directory, ZIP, or single HTML file with --url.")
        names: set[str] = set()
        count = 0
        for root, dirs, files in os.walk(path):
            root_path = Path(root)
            count += len(dirs) + len(files)
            if count > MAX_ENTRIES:
                raise BundleError(f"A directory may contain up to {MAX_ENTRIES} entries.")
            dirs[:] = [d for d in dirs if not _ignored(d) and not (root_path / d).is_symlink()]
            for file in files:
                entry = root_path / file
                if not _ignored(file) and not entry.is_symlink() and entry.is_file():
                    names.add(_member(entry.relative_to(path).as_posix()))

        def read(name: str) -> bytes:
            with (path / name).open("rb") as stream:
                return stream.read(MAX_PAGE_BYTES + 1)

        return _bundle(names, read, site)
    except OSError as exc:
        raise BundleError(f"Could not read site files: {exc}") from exc


def read_site_preview(start_url: str, site: str, settings: Settings, *, max_pages: int = 20
                      ) -> tuple[list[tuple[str, str]], list[str]]:
    """Read public preview HTML. Translate preview paths to the project's launch host."""
    if not 1 <= max_pages <= MAX_PAGES:
        raise BundleError(f"The preview limit must be between 1 and {MAX_PAGES} pages.")
    try:
        start = assert_safe_url(_url(start_url), resolve=False, keep_trailing_slash=True)
    except UnsafeURL as exc:
        raise BundleError(str(exc)) from exc
    origin = "https://" + clean_site(site)
    crawler = Crawler(user_agent=settings.crawl_user_agent, delay_seconds=settings.crawl_delay_seconds,
                      timeout=settings.request_timeout_seconds, allow_private=False)
    try:
        batch = crawler.crawl(start, sitemap_url=None, max_pages=max_pages)
    finally:
        crawler.close()
    notices = list(batch.warnings)
    pages = []
    seen = set()
    for fetched in batch.pages:
        final = fetched.final_url or fetched.url
        if fetched.error or fetched.blocked or not fetched.html or not same_site(start, final):
            notices.append(f"Skipped {fetched.url}. {fetched.error or 'Empty or redirected outside preview host.'}")
            continue
        if fetched.content_type and "html" not in fetched.content_type.lower():
            notices.append(f"Skipped {final}. Content type was {fetched.content_type}.")
            continue
        launch = _canonical(fetched.html, final)
        if not _belongs(launch, origin):
            if not same_site(launch, start):
                notices.append(f"Skipped {final}. Its canonical points outside the preview and launch sites.")
                continue
            parts = urlsplit(launch)
            launch = urlunsplit(("https", urlsplit(origin).netloc, parts.path, parts.query, ""))
        key = loose_key(launch)
        if key in seen:
            notices.append(f"Skipped duplicate launch URL {launch}.")
            continue
        seen.add(key)
        pages.append((launch, fetched.html))
    if not pages and notices:
        raise BundleError("No usable preview pages. " + " ".join(notices[:3]))
    if len(batch.pages) >= max_pages:
        notices.append(f"Preview crawl reached its {max_pages}-page limit.")
    return validate_pages(pages, site), notices
