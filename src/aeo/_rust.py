"""Optional bridge to the compiled Rust working layer (``ranksim_core``).

All working-layer Python modules transparently delegate to ``ranksim_core``
when the native PyO3 extension is installed, and automatically fall back to
their pure-Python implementations when it is absent or when
``RANKSIM_DISABLE_RUST=1`` is set (used by parity tests and environments
without a Rust build).
"""

from __future__ import annotations

import os
from types import ModuleType
from typing import Any

_UNSET = object()
_CACHED_MODULE: Any = _UNSET


def _rust_disabled() -> bool:
    flag = os.environ.get("RANKSIM_DISABLE_RUST", "").strip().lower()
    return flag in {"1", "true", "yes", "on"}


def _load_module() -> ModuleType | None:
    global _CACHED_MODULE
    if _CACHED_MODULE is _UNSET:
        try:
            import ranksim_core  # type: ignore[import-not-found]
        except ImportError:
            _CACHED_MODULE = None
        else:
            _CACHED_MODULE = ranksim_core
    return _CACHED_MODULE


def get_rust_core() -> ModuleType | None:
    """Return the compiled ``ranksim_core`` module, or ``None`` if disabled/unavailable."""
    if _rust_disabled():
        return None
    return _load_module()


def rust_enabled() -> bool:
    """Return True when calls will execute in compiled Rust."""
    return get_rust_core() is not None


def backend_info() -> dict[str, str]:
    """Describe the active working-layer backend for diagnostics and tests."""
    if _rust_disabled():
        return {"backend": "python", "reason": "disabled_by_env"}
    mod = _load_module()
    if mod is None:
        return {"backend": "python", "reason": "extension_not_built"}
    info = mod.backend_info()
    return {str(k): str(v) for k, v in info.items()}
