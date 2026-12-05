"""Google-only rank simulator for a small focused index.

Predicted positions are model scores. They are not live Google ranks.
"""

from __future__ import annotations

import os
from urllib.parse import urlsplit


def normalize_domain(value: str | None) -> str:
    raw = (value or "").strip().lower()
    if not raw:
        return ""
    if "://" in raw:
        raw = urlsplit(raw).hostname or ""
    raw = raw.split("/")[0].strip().strip(".")
    if raw.startswith("www."):
        raw = raw[4:]
    return raw


def resolve_target_domain(domain: str | None = None) -> str:
    chosen = normalize_domain(domain)
    if chosen:
        return chosen
    return normalize_domain(os.environ.get("RANKSIM_DOMAIN"))


def is_target_domain(host_or_url: str, target_domain: str | None = None) -> bool:
    target = resolve_target_domain(target_domain)
    if not target:
        return False
    host = normalize_domain(host_or_url)
    if not host:
        return False
    return host == target or host.endswith("." + target)

