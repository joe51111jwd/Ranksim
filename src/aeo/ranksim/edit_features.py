"""Deterministic structural/relevance diff features and cached LLM edit classifier."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from collections import Counter
from datetime import datetime, timezone
from difflib import SequenceMatcher, unified_diff
from pathlib import Path
from typing import Any, Iterable

from aeo.config import get_settings
from aeo.rank.bm25 import bm25_scores
from aeo.rank.vectors import cosine, l2_normalize
from aeo.ranksim.bm25f import bm25f_scores
from aeo.ranksim.features import url_text
from aeo.ranksim.hygiene import CleanHtmlResult
from aeo.ranksim.llm import LlmReply, OpenRouterLlm, estimate_cost, openrouter_key
from aeo.textutil import normalize_space, tokenize, tokenize_for_search

DEFAULT_EDIT_LLM_MODEL = "deepseek/deepseek-v4.1-flash-1017"
COSMETIC_NOISE_THRESHOLD = 0.02
MAX_DIFF_CHARS = 6000
EMBED_DIM = 256

REQUIRED_LLM_KEYS: tuple[str, ...] = (
    "edit_category",
    "intent_alignment_delta",
    "specificity_depth_delta",
    "before_relevance",
    "after_relevance",
    "summary",
)
_NUMERIC_LLM_KEYS: tuple[str, ...] = (
    "intent_alignment_delta",
    "specificity_depth_delta",
    "before_relevance",
    "after_relevance",
)

# Conservative fallback rate ($/1M tokens) when model is not in llm.LIST_RATES
_FALLBACK_RATE_PER_1M = (0.30, 1.00)
_FALLBACK_CALL_USD = 0.002

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def compute_pct_text_changed(before_text: str, after_text: str) -> float:
    """Token-level change distance in [0.0, 1.0] between two main_text strings."""
    tok_a = tokenize(before_text or "")
    tok_b = tokenize(after_text or "")
    if not tok_a and not tok_b:
        return 0.0
    if not tok_a or not tok_b:
        return 1.0
    if tok_a == tok_b:
        return 0.0
    if max(len(tok_a), len(tok_b)) <= 4000:
        ratio = SequenceMatcher(None, tok_a, tok_b, autojunk=False).ratio()
        return round(max(0.0, min(1.0, 1.0 - ratio)), 6)
    counts_a = Counter(tok_a)
    counts_b = Counter(tok_b)
    overlap = sum((counts_a & counts_b).values())
    dist = 1.0 - (2.0 * overlap) / (len(tok_a) + len(tok_b))
    return round(max(0.0, min(1.0, dist)), 6)


def _schema_set(schema_types: Any) -> set[str]:
    if not schema_types:
        return set()
    if isinstance(schema_types, str):
        stripped = schema_types.strip()
        if stripped.startswith("["):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    return {str(x).strip() for x in parsed if str(x).strip()}
            except json.JSONDecodeError:
                pass
        return {part.strip() for part in stripped.split(",") if part.strip()}
    if isinstance(schema_types, Iterable):
        return {str(x).strip() for x in schema_types if str(x).strip()}
    return set()


def _count_subheadings(headings_text: str, h1: str) -> int:
    text = (headings_text or "").strip()
    if not text:
        return 0
    if "\n" in text:
        parts = [line.strip() for line in text.splitlines() if line.strip()]
    elif " | " in text:
        parts = [part.strip() for part in text.split(" | ") if part.strip()]
    else:
        parts = [text]
    norm_h1 = normalize_space(h1 or "").lower()
    if norm_h1:
        for idx, item in enumerate(parts):
            if normalize_space(item).lower() == norm_h1:
                parts.pop(idx)
                break
    return len(parts)


def _query_terms(query: str) -> list[str]:
    seen: list[str] = []
    for tok in tokenize_for_search(query or "") or tokenize(query or ""):
        if tok not in seen:
            seen.append(tok)
    return seen


def _query_token_coverage(query_terms: list[str], page: CleanHtmlResult) -> float:
    if not query_terms:
        return 0.0
    combined = f"{page.title or ''} {page.h1 or ''} {page.headings_text or ''} {page.main_text or ''}"
    page_tokens = set(tokenize_for_search(combined) or tokenize(combined))
    hits = sum(1 for term in query_terms if term in page_tokens)
    return hits / len(query_terms)


def _tfidf_hash_cosine_delta(query: str, before: CleanHtmlResult, after: CleanHtmlResult) -> float:
    q_tokens = tokenize_for_search(query or "") or tokenize(query or "")
    if not q_tokens:
        return 0.0
    b_text = f"{before.title or ''} {before.h1 or ''} {before.headings_text or ''} {before.main_text or ''}"
    a_text = f"{after.title or ''} {after.h1 or ''} {after.headings_text or ''} {after.main_text or ''}"
    b_tokens = tokenize_for_search(b_text) or tokenize(b_text)
    a_tokens = tokenize_for_search(a_text) or tokenize(a_text)

    docs = [q_tokens, b_tokens, a_tokens]
    n_docs = len(docs)
    df: dict[str, int] = {}
    for doc in docs:
        for tok in set(doc):
            df[tok] = df.get(tok, 0) + 1

    def _embed(tokens: list[str]) -> list[float]:
        if not tokens:
            return [0.0] * EMBED_DIM
        tf = Counter(tokens)
        vec = [0.0] * EMBED_DIM
        for tok, count in tf.items():
            idf = math.log(1.0 + (n_docs - df.get(tok, 0) + 0.5) / (df.get(tok, 0) + 0.5))
            weight = (1.0 + math.log(count)) * idf
            digest = hashlib.sha256(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % EMBED_DIM
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[idx] += sign * weight
        return l2_normalize(vec)

    q_vec = _embed(q_tokens)
    b_vec = _embed(b_tokens)
    a_vec = _embed(a_tokens)
    return cosine(q_vec, a_vec) - cosine(q_vec, b_vec)


def extract_edit_diff_features(
    before: CleanHtmlResult,
    after: CleanHtmlResult,
    query: str,
    *,
    before_cat_pr: float = 0.0,
    after_cat_pr: float = 0.0,
) -> dict[str, float | int | bool | list[str]]:
    """Compute deterministic structural and query-relevance diff features ($0)."""
    if (
        before.main_text_sha256
        and after.main_text_sha256
        and before.main_text_sha256 == after.main_text_sha256
    ):
        pct_text_changed = 0.0
    else:
        pct_text_changed = compute_pct_text_changed(before.main_text or "", after.main_text or "")

    before_wc = int(before.word_count or 0)
    after_wc = int(after.word_count or 0)
    delta_word_count = after_wc - before_wc
    word_count_ratio = float(after_wc / max(before_wc, 1))

    before_title = normalize_space(before.title or "")
    after_title = normalize_space(after.title or "")
    title_changed = before_title != after_title

    before_h1 = normalize_space(before.h1 or "")
    after_h1 = normalize_space(after.h1 or "")
    h1_changed = before_h1 != after_h1

    title_bm25 = bm25_scores(query, [before.title or "", after.title or ""])
    h1_bm25 = bm25_scores(query, [before.h1 or "", after.h1 or ""])
    headings_bm25 = bm25_scores(query, [before.headings_text or "", after.headings_text or ""])
    body_bm25 = bm25_scores(
        query,
        [(before.main_text or "")[:50_000], (after.main_text or "")[:50_000]],
    )
    fielded_bm25f = bm25f_scores(
        query,
        [
            {
                "title": before.title or "",
                "h1": before.h1 or "",
                "headings": before.headings_text or "",
                "url": url_text(before.canonical_url or before.url or ""),
                "anchor": "",
                "body": (before.main_text or "")[:50_000],
            },
            {
                "title": after.title or "",
                "h1": after.h1 or "",
                "headings": after.headings_text or "",
                "url": url_text(after.canonical_url or after.url or ""),
                "anchor": "",
                "body": (after.main_text or "")[:50_000],
            },
        ],
    )

    delta_h2_count = _count_subheadings(after.headings_text or "", after.h1 or "") - _count_subheadings(
        before.headings_text or "", before.h1 or ""
    )
    delta_table_count = int(after.table_count or 0) - int(before.table_count or 0)
    added_faq = bool(after.has_faq) and not bool(before.has_faq)

    before_schemas = _schema_set(before.schema_types)
    after_schemas = _schema_set(after.schema_types)
    added_schema_types = sorted(after_schemas - before_schemas)
    added_schema_count = len(added_schema_types)

    delta_internal_links = int(after.internal_link_count or 0) - int(before.internal_link_count or 0)
    delta_external_links = int(after.external_link_count or 0) - int(before.external_link_count or 0)

    before_upd = (before.updated_date or "").strip()
    after_upd = (after.updated_date or "").strip()
    updated_date_refreshed = bool(after_upd) and (after_upd != before_upd)

    q_terms = _query_terms(query)
    delta_query_token_coverage = _query_token_coverage(q_terms, after) - _query_token_coverage(
        q_terms, before
    )
    delta_embedding_query_cosine = _tfidf_hash_cosine_delta(query, before, after)
    delta_cat_internal_pagerank = float(after_cat_pr) - float(before_cat_pr)

    return {
        "pct_text_changed": float(pct_text_changed),
        "delta_word_count": int(delta_word_count),
        "word_count_ratio": round(word_count_ratio, 6),
        "title_changed": bool(title_changed),
        "delta_bm25_title": round(float(title_bm25[1] - title_bm25[0]), 6),
        "h1_changed": bool(h1_changed),
        "delta_bm25_h1": round(float(h1_bm25[1] - h1_bm25[0]), 6),
        "delta_h2_count": int(delta_h2_count),
        "delta_bm25_headings": round(float(headings_bm25[1] - headings_bm25[0]), 6),
        "delta_bm25_body": round(float(body_bm25[1] - body_bm25[0]), 6),
        "delta_bm25f": round(float(fielded_bm25f[1] - fielded_bm25f[0]), 6),
        "delta_table_count": int(delta_table_count),
        "added_faq": bool(added_faq),
        "added_schema_count": int(added_schema_count),
        "added_schema_types": added_schema_types,
        "delta_internal_links": int(delta_internal_links),
        "delta_external_links": int(delta_external_links),
        "updated_date_refreshed": bool(updated_date_refreshed),
        "delta_query_token_coverage": round(float(delta_query_token_coverage), 6),
        "delta_embedding_query_cosine": round(float(delta_embedding_query_cosine), 6),
        "delta_cat_internal_pagerank": round(float(delta_cat_internal_pagerank), 6),
    }


def _split_diff_lines(text: str) -> list[str]:
    raw = (text or "").strip()
    if not raw:
        return []
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if len(lines) == 1 and len(lines[0]) > 240:
        # Sentence-split single-paragraph blobs so unified_diff stays compact
        parts = re.split(r"(?<=[.!?])\s+", lines[0])
        return [p.strip() for p in parts if p.strip()]
    return lines


def build_compact_diff(
    before: CleanHtmlResult,
    after: CleanHtmlResult,
    *,
    max_chars: int = MAX_DIFF_CHARS,
) -> str:
    """Build a compact unified diff <= max_chars of title, H1, headings, and changed body lines."""
    sections: list[str] = []
    b_title = normalize_space(before.title or "")
    a_title = normalize_space(after.title or "")
    if b_title != a_title:
        sections.append(f"Title:\n- {b_title}\n+ {a_title}")
    else:
        sections.append(f"Title (unchanged): {a_title}")

    b_h1 = normalize_space(before.h1 or "")
    a_h1 = normalize_space(after.h1 or "")
    if b_h1 != a_h1:
        sections.append(f"H1:\n- {b_h1}\n+ {a_h1}")
    else:
        sections.append(f"H1 (unchanged): {a_h1}")

    h_diff = list(
        unified_diff(
            _split_diff_lines(before.headings_text or ""),
            _split_diff_lines(after.headings_text or ""),
            fromfile="before_headings",
            tofile="after_headings",
            n=1,
            lineterm="",
        )
    )
    if h_diff:
        sections.append("Headings diff:\n" + "\n".join(h_diff))

    b_diff = list(
        unified_diff(
            _split_diff_lines(before.main_text or ""),
            _split_diff_lines(after.main_text or ""),
            fromfile="before_body",
            tofile="after_body",
            n=1,
            lineterm="",
        )
    )
    if b_diff:
        sections.append("Body diff:\n" + "\n".join(b_diff))

    joined = "\n\n".join(sections)
    if len(joined) <= max_chars:
        return joined
    suffix = "\n...[truncated]"
    return joined[: max(0, max_chars - len(suffix))] + suffix


def _spent_usd_from_log(spend_log: Path) -> float:
    if not spend_log.is_file():
        return 0.0
    total = 0.0
    for line in spend_log.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text:
            continue
        try:
            row = json.loads(text)
            val = float(row.get("estimated_usd") or 0.0)
            if math.isfinite(val) and val > 0.0:
                total += val
        except (ValueError, TypeError):
            continue
    return total


def _estimate_reply_usd(reply: LlmReply) -> float:
    if reply.estimated_usd is not None and math.isfinite(reply.estimated_usd):
        return max(0.0, float(reply.estimated_usd))
    listed = estimate_cost(reply.model, reply.input_tokens, reply.output_tokens)
    if listed is not None:
        return max(0.0, float(listed))
    if reply.input_tokens is not None and reply.output_tokens is not None:
        in_rate, out_rate = _FALLBACK_RATE_PER_1M
        return (reply.input_tokens * in_rate + reply.output_tokens * out_rate) / 1_000_000.0
    return _FALLBACK_CALL_USD


def _parse_strict_llm_json(raw_text: str) -> dict[str, Any] | None:
    text = (raw_text or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = _CODE_FENCE_RE.sub("", text).strip()
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    for key in REQUIRED_LLM_KEYS:
        if key not in payload:
            return None
    category = str(payload.get("edit_category") or "").strip()
    summary = str(payload.get("summary") or "").strip()
    if not category:
        return None
    parsed: dict[str, Any] = {
        "edit_category": category,
        "summary": summary,
    }
    for key in _NUMERIC_LLM_KEYS:
        raw_val = payload.get(key)
        if isinstance(raw_val, bool) or raw_val is None:
            return None
        try:
            num = float(raw_val)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(num):
            return None
        parsed[key] = num
    return parsed


def _resolve_edit_llm() -> OpenRouterLlm | None:
    settings = get_settings()
    key = openrouter_key(settings)
    if not key:
        return None
    model = (settings.ranksim_llm_model or "").strip() or DEFAULT_EDIT_LLM_MODEL
    return OpenRouterLlm(key, model)


def classify_edit_with_llm(
    before: CleanHtmlResult,
    after: CleanHtmlResult,
    query: str,
    *,
    llm: Any = None,
    cache_dir: Path = Path("data/cache/edit_llm"),
    max_usd: float = 25.0,
) -> dict[str, Any] | None:
    """Classify a material page edit using OpenRouter (cached on disk, capped by max_usd).

    Returns ``{"edit_category": "cosmetic_noise", ...}`` at $0 when ``pct_text_changed < 0.02``.
    Returns ``None`` cleanly when no API key / available LLM is configured, budget is exhausted,
    or the LLM response is invalid (never invents scores).
    """
    if (
        before.main_text_sha256
        and after.main_text_sha256
        and before.main_text_sha256 == after.main_text_sha256
    ):
        pct = 0.0
    else:
        pct = compute_pct_text_changed(before.main_text or "", after.main_text or "")

    if pct < COSMETIC_NOISE_THRESHOLD:
        return {
            "edit_category": "cosmetic_noise",
            "intent_alignment_delta": 0.0,
            "specificity_depth_delta": 0.0,
            "before_relevance": 0.0,
            "after_relevance": 0.0,
            "summary": "Cosmetic or negligible text change (<2% tokens changed).",
            "skipped_llm": True,
            "estimated_usd": 0.0,
            "cache_hit": False,
        }

    b_sha = before.main_text_sha256 or hashlib.sha256((before.main_text or "").encode("utf-8")).hexdigest()
    a_sha = after.main_text_sha256 or hashlib.sha256((after.main_text or "").encode("utf-8")).hexdigest()
    cache_key = hashlib.sha256(f"{b_sha}{a_sha}{query}".encode("utf-8")).hexdigest()

    cache_root = Path(cache_dir)
    cache_path = cache_root / f"{cache_key}.json"
    if cache_path.is_file():
        try:
            saved = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = None
        if isinstance(saved, dict) and all(k in saved for k in REQUIRED_LLM_KEYS):
            return {**saved, "cache_hit": True, "estimated_usd": 0.0}

    client = llm if llm is not None else _resolve_edit_llm()
    if client is None or getattr(client, "available", True) is False:
        return None

    spend_log = cache_root / "spend_log.jsonl"
    if max_usd <= 0.0 or _spent_usd_from_log(spend_log) >= max_usd:
        return None

    diff_text = build_compact_diff(before, after, max_chars=MAX_DIFF_CHARS)
    system_prompt = (
        "You classify web page edits for search ranking analysis. "
        "Respond strictly with valid JSON containing only the keys: "
        "edit_category (string), intent_alignment_delta (float in [-1, 1]), "
        "specificity_depth_delta (float in [-1, 1]), before_relevance (float in [0, 1]), "
        "after_relevance (float in [0, 1]), and summary (short string)."
    )
    user_prompt = f"Target search query: {query}\n\nCompact page diff:\n{diff_text}"

    try:
        raw_reply = client.complete(system_prompt, user_prompt)
    except Exception:
        return None

    if isinstance(raw_reply, LlmReply):
        if raw_reply.stub:
            return None
        reply_obj = raw_reply
    elif isinstance(raw_reply, str):
        reply_obj = LlmReply(text=raw_reply, provider="injected", stub=False, model=DEFAULT_EDIT_LLM_MODEL)
    elif isinstance(raw_reply, dict):
        reply_obj = LlmReply(
            text=json.dumps(raw_reply),
            provider="injected",
            stub=False,
            model=DEFAULT_EDIT_LLM_MODEL,
        )
    else:
        text_attr = getattr(raw_reply, "text", None)
        if not isinstance(text_attr, str) or getattr(raw_reply, "stub", False):
            return None
        reply_obj = LlmReply(
            text=text_attr,
            provider=str(getattr(raw_reply, "provider", "injected")),
            stub=False,
            model=str(getattr(raw_reply, "model", DEFAULT_EDIT_LLM_MODEL)),
            input_tokens=getattr(raw_reply, "input_tokens", None),
            output_tokens=getattr(raw_reply, "output_tokens", None),
            estimated_usd=getattr(raw_reply, "estimated_usd", None),
        )

    parsed = _parse_strict_llm_json(reply_obj.text)
    if parsed is None:
        return None

    cost_usd = _estimate_reply_usd(reply_obj)
    cache_root.mkdir(parents=True, exist_ok=True)
    with spend_log.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "at": datetime.now(timezone.utc).isoformat(),
                    "cache_key": cache_key,
                    "model": reply_obj.model or DEFAULT_EDIT_LLM_MODEL,
                    "input_tokens": reply_obj.input_tokens,
                    "output_tokens": reply_obj.output_tokens,
                    "estimated_usd": cost_usd,
                }
            )
            + "\n"
        )

    tmp = cache_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(parsed, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, cache_path)
    return {**parsed, "cache_hit": False, "estimated_usd": cost_usd}
