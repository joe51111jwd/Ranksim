"""HTML hygiene, quarantine classification, canonicalization, SimHash, and link extraction."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup, Tag

from aeo.crawl.urls import domain_of
from aeo.ranksim.forecast.config import EXCLUDED_SITES

try:
    import trafilatura  # type: ignore[import-untyped]
except ImportError:
    trafilatura = None  # type: ignore[assignment]


QUARANTINE_STATUSES: frozenset[str] = frozenset(
    {
        "clean",
        "bot_block",
        "soft_404",
        "js_shell",
        "login_wall",
        "spam_doorway",
        "thin",
        "error",
    }
)

_SLD2: frozenset[str] = frozenset({"co", "com", "org", "net", "gov", "ac", "edu", "or", "ne"})
_TRACKING_PARAMS: frozenset[str] = frozenset({"fbclid", "gclid", "ref", "msclkid"})
_TRACKING_PREFIXES: tuple[str, ...] = ("utm_", "mc_")

_JUNK_TAGS: tuple[str, ...] = ("script", "style", "noscript", "nav", "header", "footer", "aside", "svg", "iframe")
_NAV_TAGS: frozenset[str] = frozenset({"nav", "header", "footer"})
_NAV_ROLES: frozenset[str] = frozenset({"navigation", "banner", "contentinfo", "menubar", "menu"})
_NAV_TOKENS: frozenset[str] = frozenset(
    {"nav", "navbar", "navigation", "menu", "menubar", "submenu", "footer", "header", "topbar", "breadcrumb", "breadcrumbs"}
)

_SKIP_SCHEMES: tuple[str, ...] = ("#", "mailto:", "javascript:", "tel:", "data:", "sms:")

_BOT_BLOCK_STRUCTURAL: tuple[str, ...] = (
    "cf-browser-verification",
    "cf-challenge",
    "challenge-platform",
    "cf_chl_opt",
    "_incapsula_resource",
    "captcha-delivery.com",
    "px-captcha",
)
_BOT_BLOCK_MARKERS: tuple[str, ...] = (
    "just a moment",
    "cf-browser-verification",
    "attention required",
    "verify you are human",
    "datadome",
    "perimeterx",
    "incapsula",
    "access denied",
)

_SOFT_404_PHRASES: tuple[str, ...] = (
    "page not found",
    "nothing found",
    "doesn't exist",
    "does not exist",
    "could not be found",
    "page cannot be found",
)

_JS_SHELL_MARKERS: tuple[str, ...] = (
    "enable javascript",
    "javascript is required",
    "javascript is disabled",
)

_LOGIN_WALL_MARKERS: tuple[str, ...] = (
    "sign in to continue",
    "log in to view",
    "login to view",
    "log in to continue",
    "create an account to view",
    "create an account to continue",
    "create a free account to continue",
    "subscribe to continue",
    "subscribe to read",
    "this article is for subscribers",
    "this content is for subscribers",
    "members only",
    "members-only",
    "unlock this article",
    "unlock this story",
)

_SPAM_PHRASES: tuple[str, ...] = (
    "slot gacor",
    "judi online",
    "rtp live",
    "pragmatic play",
    "bandar togel",
    "daftar slot",
    "situs slot",
    "link alternatif",
    "agen slot",
    "online casino",
    "casino online",
    "free spins",
    "no deposit bonus",
    "sports betting",
    "betting site",
    "poker online",
    "buy viagra",
    "generic viagra",
    "cheap cialis",
    "online pharmacy",
    "no prescription",
    "buy xanax",
    "buy adderall",
    "penis enlargement",
    "escort service",
    "claim free crypto",
    "airdrop claim",
    "connect wallet",
    "wallet drainer",
    "presale token",
    "100x gem",
    "bitcoin doubler",
    "seed phrase",
    "guaranteed profit",
    "binary options",
    "buy backlinks",
    "apk mod",
)

_SPAM_WORDS_RE = re.compile(
    r"\b(?:casino|gambling|slots|jackpot|roulette|baccarat|poker|togel|gacor|maxwin|sbobet|"
    r"viagra|cialis|kamagra|levitra|tramadol|xanax|pharma|airdrop|presale|crypto|forex)\b"
)

_WORD_RE = re.compile(r"[a-z0-9]+")
_ALPHA_RE = re.compile(r"[a-zA-Z]+")
_CONSONANT_RUN_RE = re.compile(r"[bcdfghjklmnpqrstvwxz]{5,}")
_MIXED_ALNUM_RE = re.compile(r"(?:[a-z]+\d+[a-z]+|\d+[a-z]+\d+)")
_LD_JSON_RE = re.compile(r"ld\+json", re.I)
_MULTI_SLASH_RE = re.compile(r"/{2,}")
_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9]+")
_EMPTY_SHELL_DIV_RE = re.compile(
    r'<div\b[^>]*\bid\s*=\s*["\'](?:root|__next)["\'][^>]*>\s*</div>',
    re.I,
)

_META_UPDATED_KEYS: tuple[str, ...] = (
    "article:modified_time",
    "og:updated_time",
    "lastmod",
    "datemodified",
    "dc.date.modified",
)
_META_PUBLISHED_KEYS: tuple[str, ...] = (
    "article:published_time",
    "pubdate",
    "datepublished",
    "date",
    "dc.date.issued",
    "sailthru.date",
)


@dataclass(frozen=True)
class ExtractedLink:
    url: str
    domain: str
    anchor: str
    edge_type: str  # "internal_body", "internal_nav", or "cross_domain"


@dataclass
class CleanHtmlResult:
    url: str
    canonical_url: str
    domain: str
    http_status: int
    quarantine_status: str
    quarantine_reason: str
    title: str
    h1: str
    headings_text: str
    main_text: str
    word_count: int
    table_count: int
    has_faq: bool
    schema_types: list[str]
    updated_date: str | None
    raw_html_sha256: str
    main_text_sha256: str
    simhash64: str
    links: list[ExtractedLink] = field(default_factory=list)
    internal_link_count: int = 0
    external_link_count: int = 0

    @property
    def is_clean(self) -> bool:
        return self.quarantine_status == "clean"


def _extract_host(url_or_host: str | None) -> str:
    text = str(url_or_host or "").strip()
    if not text:
        return ""
    if "://" in text:
        host = (urlsplit(text).hostname or "").lower().strip(".")
    elif "/" in text or ":" in text:
        host = (urlsplit("http://" + text).hostname or "").lower().strip(".")
    else:
        host = text.lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def registered_domain(url_or_host: str | None) -> str:
    """Return the registrable domain for a URL or host (folding subdomains & www)."""
    host = _extract_host(url_or_host)
    if not host:
        return ""
    labels = [part for part in host.split(".") if part]
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SLD2:
        return ".".join(labels[-3:])
    if len(labels) >= 2:
        return ".".join(labels[-2:])
    return host


def is_excluded_site(url_or_domain: str | None) -> bool:
    """True when URL or host belongs to EXCLUDED_SITES (including any subdomain)."""
    host = _extract_host(url_or_domain)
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


def assert_not_excluded(url_or_domain: str | None) -> None:
    if is_excluded_site(url_or_domain):
        raise ValueError(f"excluded client site: {url_or_domain}")


def canonicalize_url(url: str) -> str:
    """Normalize scheme/host lowercase, strip fragments & tracking params, normalize slashes."""
    raw = (url or "").strip()
    parts = urlsplit(raw)
    scheme = (parts.scheme or "").lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"Only http and https URLs are supported: {url!r}")
    if parts.username or parts.password:
        raise ValueError("URLs with credentials are not allowed")
    host = (parts.hostname or "").lower().strip(".")
    if not host:
        raise ValueError(f"URL is missing a host: {url!r}")
    port = parts.port
    shown = f"[{host}]" if ":" in host else host
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{shown}:{port}"
    else:
        netloc = shown

    path = _MULTI_SLASH_RE.sub("/", parts.path or "/")
    if not path.startswith("/"):
        path = "/" + path
    if path != "/" and path.endswith("/"):
        path = path[:-1]

    kept_params: list[tuple[str, str]] = []
    if parts.query:
        for key, value in parse_qsl(parts.query, keep_blank_values=True):
            low = key.lower()
            if low in _TRACKING_PARAMS or low.startswith(_TRACKING_PREFIXES):
                continue
            kept_params.append((key, value))
    query = urlencode(kept_params, doseq=True)
    return urlunsplit((scheme, netloc, path, query, ""))


def content_sha256(text: str) -> str:
    """SHA-256 hex digest of lowercased, whitespace-collapsed text."""
    collapsed = " ".join((text or "").lower().split())
    return hashlib.sha256(collapsed.encode("utf-8")).hexdigest()


def simhash64(text: str) -> str:
    """Deterministic 64-bit token SimHash formatted as a 16-char lowercase hex string."""
    tokens = _WORD_RE.findall((text or "").lower())
    if not tokens:
        return "0" * 16
    weights = Counter(tokens)
    acc = [0] * 64
    for token, weight in weights.items():
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        h = int.from_bytes(digest, "big")
        for bit in range(64):
            if (h >> bit) & 1:
                acc[bit] += weight
            else:
                acc[bit] -= weight
    fingerprint = 0
    for bit, score in enumerate(acc):
        if score > 0:
            fingerprint |= 1 << bit
    return f"{fingerprint:016x}"


def hamming_distance(a: str, b: str) -> int:
    """Bitwise Hamming distance between two 64-bit hex SimHashes."""
    a_clean = (a or "").strip().lower().removeprefix("0x")
    b_clean = (b or "").strip().lower().removeprefix("0x")
    if not a_clean or not b_clean:
        raise ValueError("SimHash values must be non-empty hex strings")
    return (int(a_clean, 16) ^ int(b_clean, 16)).bit_count()


def _collapse_space(text: str) -> str:
    return " ".join((text or "").split())


def _real_word_count(text: str) -> int:
    if not text:
        return 0
    return sum(1 for tok in text.split() if any(ch.isalnum() for ch in tok))


def _is_nav_ancestor(tag: Tag) -> bool:
    for parent in tag.parents:
        if not isinstance(parent, Tag):
            continue
        name = (parent.name or "").lower()
        if name in {"body", "html", "[document]"}:
            break
        if name in _NAV_TAGS:
            return True
        role = str(parent.get("role") or "").strip().lower()
        if role in _NAV_ROLES:
            return True
        classes = parent.get("class") or []
        if isinstance(classes, str):
            classes = [classes]
        ident = str(parent.get("id") or "")
        raw_attrs = " ".join([*map(str, classes), ident]).lower()
        if raw_attrs:
            tokens = set(_TOKEN_SPLIT_RE.split(raw_attrs))
            if tokens & _NAV_TOKENS:
                return True
    return False


def _extract_links(soup: BeautifulSoup, base_url: str, page_reg_domain: str) -> list[ExtractedLink]:
    try:
        canon_base = canonicalize_url(base_url)
    except ValueError:
        canon_base = base_url

    links: list[ExtractedLink] = []
    seen: set[tuple[str, str]] = set()
    for anchor_tag in soup.find_all("a", href=True):
        href = str(anchor_tag.get("href") or "").strip()
        if not href or href.lower().startswith(_SKIP_SCHEMES):
            continue
        resolved = urljoin(base_url, href)
        try:
            target_url = canonicalize_url(resolved)
        except ValueError:
            continue
        if is_excluded_site(target_url):
            continue
        if target_url == canon_base:
            continue

        target_domain = domain_of(target_url)
        target_reg = registered_domain(target_url)
        if page_reg_domain and target_reg and target_reg == page_reg_domain:
            edge_type = "internal_nav" if _is_nav_ancestor(anchor_tag) else "internal_body"
        else:
            edge_type = "cross_domain"

        dedup_key = (target_url, edge_type)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        anchor_text = _collapse_space(anchor_tag.get_text(" ", strip=True))[:300]
        links.append(
            ExtractedLink(
                url=target_url,
                domain=target_domain,
                anchor=anchor_text,
                edge_type=edge_type,
            )
        )
    return links


def _walk_jsonld(node: object, schema_types: list[str], dates: dict[str, str]) -> None:
    if isinstance(node, dict):
        kind = node.get("@type")
        kinds = kind if isinstance(kind, list) else [kind]
        for item in kinds:
            if item is not None:
                s = str(item).strip()
                if s and s not in schema_types:
                    schema_types.append(s)
        for key, value in node.items():
            low = str(key).lower()
            if isinstance(value, str) and value.strip():
                if low == "datemodified":
                    dates.setdefault("updated", value.strip())
                elif low in {"datepublished", "datecreated"}:
                    dates.setdefault("published", value.strip())
            else:
                _walk_jsonld(value, schema_types, dates)
    elif isinstance(node, list):
        for item in node:
            _walk_jsonld(item, schema_types, dates)


def _extract_bs4_main_text(html: str) -> tuple[str, int]:
    soup = BeautifulSoup(html or "", "lxml")
    for tag_name in _JUNK_TAGS:
        for el in soup.find_all(tag_name):
            el.decompose()
    root = soup.find("main") or soup.find("article") or soup.body or soup
    table_count = len(root.find_all("table"))
    blocks: list[str] = []
    for elem in root.find_all(["h1", "h2", "h3", "h4", "p", "li", "blockquote", "pre", "td", "th"]):
        if elem.find_parent(["p", "li", "blockquote", "pre"]) is not None and elem.name not in {"h1", "h2", "h3", "h4"}:
            continue
        txt = _collapse_space(elem.get_text(" ", strip=True))
        if txt:
            blocks.append(txt)
    structured = "\n".join(blocks).strip()
    plain = _collapse_space(root.get_text(" ", strip=True))
    if _real_word_count(structured) < 30 and _real_word_count(plain) > _real_word_count(structured):
        return plain, table_count
    return structured or plain, table_count


def _extract_main_text(html: str) -> tuple[str, int]:
    bs4_text, table_count = _extract_bs4_main_text(html)
    if trafilatura is not None:
        try:
            traf_text = trafilatura.extract(
                html,
                include_tables=True,
                include_comments=False,
                favor_precision=True,
            )
        except Exception:
            traf_text = None
        if traf_text and traf_text.strip():
            return traf_text.strip(), table_count
    return bs4_text, table_count


def _detect_faq(schema_types: list[str], title: str, headings_text: str, soup: BeautifulSoup) -> bool:
    for stype in schema_types:
        low = stype.lower()
        if "faq" in low or low == "question":
            return True
    for el in soup.find_all(attrs={"itemtype": True}):
        itemtype = str(el.get("itemtype") or "").lower()
        if "faqpage" in itemtype or "/question" in itemtype:
            return True
    combined_headings = f"{title}\n{headings_text}".lower()
    if re.search(r"\bfaq\b", combined_headings) or "frequently asked questions" in combined_headings:
        return True
    return False


def _detect_spam_doorway(
    *,
    title: str,
    h1: str,
    headings_text: str,
    main_text: str,
    body_text: str,
    word_count: int,
    external_link_count: int,
) -> str | None:
    effective_text = main_text if _real_word_count(main_text) >= 10 else body_text
    effective_wc = max(word_count, _real_word_count(effective_text), 1)

    if external_link_count >= 15 and (external_link_count / max(word_count, 1)) > 0.25:
        return f"extreme_external_link_ratio ({external_link_count} external links / {word_count} words)"

    haystack = f"{title} {h1} {headings_text} {effective_text}".lower()
    phrase_hits = [phrase for phrase in _SPAM_PHRASES if phrase in haystack]
    total_phrase_hits = sum(haystack.count(phrase) for phrase in phrase_hits)
    word_matches = _SPAM_WORDS_RE.findall(haystack)
    distinct_word_hits = len(set(word_matches))
    total_word_hits = len(word_matches)

    if len(phrase_hits) >= 2 or total_phrase_hits >= 3:
        return f"spam_keyword_burst (phrases={phrase_hits[:4]})"
    if distinct_word_hits >= 4 and total_word_hits >= 5:
        return f"spam_keyword_burst (keywords={sorted(set(word_matches))[:5]})"
    if total_word_hits >= 3 and (total_word_hits / effective_wc) >= 0.08:
        return f"spam_keyword_density ({total_word_hits}/{effective_wc})"
    if len(phrase_hits) >= 1 and distinct_word_hits >= 2 and ((total_phrase_hits + total_word_hits) / effective_wc) >= 0.05:
        return f"spam_keyword_burst (phrases={phrase_hits[:2]}, keywords={sorted(set(word_matches))[:3]})"

    text_sample = f"{title} {h1} {effective_text}".strip()
    if len(text_sample) >= 20 and text_sample.count("\ufffd") / len(text_sample) > 0.03:
        return "corrupt_encoding_noise"

    alpha_chars = [ch for ch in text_sample if ch.isalpha()]
    if len(alpha_chars) >= 30:
        non_latin = sum(1 for ch in alpha_chars if ord(ch) > 0x024F)
        if non_latin / len(alpha_chars) > 0.30:
            return f"non_english_script_ratio ({non_latin}/{len(alpha_chars)})"

    raw_tokens = text_sample.split()
    if len(raw_tokens) >= 15:
        noisy = 0
        for tok in raw_tokens:
            low = tok.lower().strip(".,;:!?\"'()[]")
            if not low:
                continue
            alpha_only = "".join(ch for ch in low if ch.isalpha())
            if len(alpha_only) >= 4 and not (tok.isupper() and len(tok) <= 5):
                if not any(v in alpha_only for v in "aeiouy") or _CONSONANT_RUN_RE.search(alpha_only):
                    noisy += 1
                    continue
            if len(low) >= 6 and _MIXED_ALNUM_RE.search(low):
                noisy += 1
                continue
            weird = sum(1 for ch in tok if not ch.isalnum() and ch not in ".,;:!?'-()\"/$%&+@#")
            if weird / len(tok) > 0.35:
                noisy += 1
        if noisy / len(raw_tokens) > 0.30:
            return f"gibberish_ascii_noise ({noisy}/{len(raw_tokens)})"

    return None


def clean_and_classify_html(url: str, html: str, http_status: int = 200) -> CleanHtmlResult:
    """Clean HTML, extract content/links/metadata, and classify quarantine status."""
    assert_not_excluded(url)

    raw_url = (url or "").strip()
    try:
        canon_input = canonicalize_url(raw_url)
    except ValueError:
        canon_input = raw_url

    domain = domain_of(canon_input)
    page_reg_domain = registered_domain(canon_input)
    raw_html_str = html or ""
    raw_html_sha256 = hashlib.sha256(raw_html_str.encode("utf-8", errors="replace")).hexdigest()

    if not raw_html_str.strip():
        return CleanHtmlResult(
            url=url,
            canonical_url=canon_input,
            domain=domain,
            http_status=int(http_status),
            quarantine_status="error",
            quarantine_reason="empty_html",
            title="",
            h1="",
            headings_text="",
            main_text="",
            word_count=0,
            table_count=0,
            has_faq=False,
            schema_types=[],
            updated_date=None,
            raw_html_sha256=raw_html_sha256,
            main_text_sha256=content_sha256(""),
            simhash64=simhash64(""),
            links=[],
            internal_link_count=0,
            external_link_count=0,
        )

    soup = BeautifulSoup(raw_html_str, "lxml")

    title = _collapse_space(soup.title.get_text(" ", strip=True)) if soup.title else ""
    if not title:
        og_title = soup.find("meta", attrs={"property": "og:title"})
        if og_title and og_title.get("content"):
            title = _collapse_space(str(og_title["content"]))

    h1_tag = soup.find("h1")
    h1 = _collapse_space(h1_tag.get_text(" ", strip=True)) if h1_tag else ""

    canonical_url = canon_input
    for link_tag in soup.find_all("link", href=True):
        rel = link_tag.get("rel")
        rels = [str(r).lower() for r in rel] if isinstance(rel, list) else [str(rel or "").lower()]
        if "canonical" in rels:
            resolved_canon = urljoin(raw_url, str(link_tag["href"]).strip())
            try:
                candidate = canonicalize_url(resolved_canon)
                assert_not_excluded(candidate)
                canonical_url = candidate
            except ValueError as exc:
                if "excluded client site" in str(exc):
                    raise
            break

    schema_types: list[str] = []
    jsonld_dates: dict[str, str] = {}
    for script in soup.find_all("script"):
        stype = str(script.get("type") or "")
        if not _LD_JSON_RE.search(stype):
            continue
        raw_ld = script.string or script.get_text() or ""
        if not raw_ld.strip():
            continue
        try:
            parsed = json.loads(raw_ld)
        except json.JSONDecodeError:
            continue
        _walk_jsonld(parsed, schema_types, jsonld_dates)

    meta_updated: str | None = None
    meta_published: str | None = None
    for meta in soup.find_all("meta"):
        key = str(meta.get("name") or meta.get("property") or "").strip().lower()
        val = str(meta.get("content") or "").strip()
        if not key or not val:
            continue
        if key in _META_UPDATED_KEYS and not meta_updated:
            meta_updated = val
        elif key in _META_PUBLISHED_KEYS and not meta_published:
            meta_published = val

    time_date: str | None = None
    time_tag = soup.find("time")
    if time_tag is not None:
        time_date = (str(time_tag.get("datetime") or "") or time_tag.get_text(strip=True)).strip() or None

    updated_date = meta_updated or jsonld_dates.get("updated") or meta_published or jsonld_dates.get("published") or time_date

    # Extract full-DOM links before boilerplate removal so nav/header/footer edges are typed properly.
    links = _extract_links(soup, canon_input, page_reg_domain)
    internal_link_count = sum(1 for item in links if item.edge_type in {"internal_body", "internal_nav"})
    external_link_count = sum(1 for item in links if item.edge_type == "cross_domain")

    # Extract headings excluding nav/footer/aside boilerplate (keeping header if it wraps h1).
    headings_list: list[str] = []
    heading_soup = BeautifulSoup(raw_html_str, "lxml")
    for tag_name in ("script", "style", "noscript", "nav", "footer", "aside"):
        for el in heading_soup.find_all(tag_name):
            el.decompose()
    for h_tag in heading_soup.find_all(["h1", "h2", "h3", "h4"]):
        txt = _collapse_space(h_tag.get_text(" ", strip=True))
        if txt:
            headings_list.append(txt)
    headings_text = "\n".join(headings_list)

    has_faq = _detect_faq(schema_types, title, headings_text, heading_soup)

    main_text, table_count = _extract_main_text(raw_html_str)
    word_count = _real_word_count(main_text)
    body_text = _collapse_space(heading_soup.body.get_text(" ", strip=True)) if heading_soup.body else _collapse_space(heading_soup.get_text(" ", strip=True))

    main_text_sha256 = content_sha256(main_text)
    doc_simhash = simhash64(main_text)

    # Quarantine classification in strict priority order:
    # error (non-503 5xx, 404, 410) -> bot_block (403, 429, 503, WAF/CAPTCHA) ->
    # soft_404 -> js_shell -> login_wall -> spam_doorway -> thin -> clean
    status_int = int(http_status)
    quarantine_status = "clean"
    quarantine_reason = ""

    raw_sample_lower = raw_html_str[:50000].lower()
    title_h1_lower = f"{title} {h1}".lower()
    wall_haystack = f"{title} {h1} {main_text} {body_text}".lower()

    if status_int in {403, 429, 503}:
        quarantine_status = "bot_block"
        quarantine_reason = f"http_{status_int}"
    elif status_int >= 500 or status_int in {404, 410}:
        quarantine_status = "error"
        quarantine_reason = f"http_{status_int}"
    elif any(marker in raw_sample_lower for marker in _BOT_BLOCK_STRUCTURAL):
        quarantine_status = "bot_block"
        quarantine_reason = "waf_challenge_marker"
    elif any(marker in title_h1_lower for marker in _BOT_BLOCK_MARKERS) or (
        word_count < 250 and any(marker in raw_sample_lower for marker in _BOT_BLOCK_MARKERS)
    ):
        quarantine_status = "bot_block"
        quarantine_reason = "bot_block_marker"
    elif status_int >= 400 and not (status_int == 401 and any(m in wall_haystack for m in _LOGIN_WALL_MARKERS)):
        quarantine_status = "error"
        quarantine_reason = f"http_{status_int}"
    elif 200 <= status_int < 300 and word_count < 150 and (
        re.search(r"\b404\b", title_h1_lower) or any(phrase in title_h1_lower for phrase in _SOFT_404_PHRASES)
    ):
        quarantine_status = "soft_404"
        quarantine_reason = "soft_404_marker"
    elif word_count < 60 and (
        _EMPTY_SHELL_DIV_RE.search(raw_html_str)
        or any(
            el is not None and not el.get_text(strip=True)
            for el in (soup.find(id="root"), soup.find(id="__next"))
        )
        or any(marker in raw_sample_lower for marker in _JS_SHELL_MARKERS)
    ):
        quarantine_status = "js_shell"
        quarantine_reason = "js_shell_marker"
    elif word_count < 120 and (
        status_int == 401 or any(marker in wall_haystack for marker in _LOGIN_WALL_MARKERS)
    ):
        quarantine_status = "login_wall"
        quarantine_reason = "login_wall_marker"
    else:
        spam_reason = _detect_spam_doorway(
            title=title,
            h1=h1,
            headings_text=headings_text,
            main_text=main_text,
            body_text=body_text,
            word_count=word_count,
            external_link_count=external_link_count,
        )
        if spam_reason is not None:
            quarantine_status = "spam_doorway"
            quarantine_reason = spam_reason
        elif word_count < 60:
            quarantine_status = "thin"
            quarantine_reason = f"word_count={word_count} < 60"

    return CleanHtmlResult(
        url=url,
        canonical_url=canonical_url,
        domain=domain,
        http_status=status_int,
        quarantine_status=quarantine_status,
        quarantine_reason=quarantine_reason,
        title=title,
        h1=h1,
        headings_text=headings_text,
        main_text=main_text,
        word_count=word_count,
        table_count=table_count,
        has_faq=has_faq,
        schema_types=schema_types,
        updated_date=updated_date,
        raw_html_sha256=raw_html_sha256,
        main_text_sha256=main_text_sha256,
        simhash64=doc_simhash,
        links=links,
        internal_link_count=internal_link_count,
        external_link_count=external_link_count,
    )
