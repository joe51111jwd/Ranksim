"""Category Web interactive explorer UI (/web) and JSON payload builder.

Security:
- `serve.py` enforces `STRICT_CSP` (`script-src 'self'; style-src 'self'`).
- Zero inline `<script>`, zero inline `<style>`, zero `style=` attributes, zero inline
  event handlers, and zero external CDN URLs.
- `WEB_JS` builds all DOM elements with `document.createElement` and `textContent`
  (zero `innerHTML` / `eval`).
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from aeo.ranksim.category_web import (
    ARCHETYPES,
    _canonicalize_url,
    _field,
    _normalize_host,
    classify_domain_archetype,
    compute_category_web_features,
    is_excluded_domain_or_url,
)
from aeo.textutil import tokenize_for_search

DEFAULT_DB_PATH = Path("data/category_web.db")
GOLDEN_ANGLE = math.pi * (3.0 - math.sqrt(5.0))
EDGE_TYPES: tuple[str, ...] = (
    "internal_body",
    "internal_nav",
    "cross_domain",
    "serp_rank",
    "semantic_knn",
)
HIGHLIGHT_MODES: tuple[tuple[str, str], ...] = (
    ("authority", "Authority / PageRank"),
    ("orphans", "Orphans & Depth"),
    ("gaps", "Category Gaps"),
    ("edits", "Winning vs Losing Edits"),
)


def _open_store(store_path: str | Path | Any) -> tuple[Any | None, bool]:
    """Return `(store, owns_store)`. Does not create empty DB files if missing."""
    if not isinstance(store_path, (str, Path)):
        return store_path, False
    path_str = str(store_path)
    if path_str != ":memory:" and not Path(path_str).is_file():
        return None, False
    from aeo.ranksim.web_store import WebStore

    return WebStore(store_path), True


def _extract_rank_from_edge(edge: Any) -> int | None:
    raw_rank = _field(edge, "rank")
    if raw_rank is not None and not isinstance(raw_rank, bool):
        try:
            val = int(raw_rank)
            if val >= 1:
                return val
        except (TypeError, ValueError):
            pass
    raw_weight = _field(edge, "weight")
    if raw_weight is not None and not isinstance(raw_weight, bool):
        try:
            w = float(raw_weight)
            if 0.0 < w <= 1.0:
                return max(1, int(round(1.0 / w)))
        except (TypeError, ValueError):
            pass
    return None


def _compute_layout(
    nodes_meta: list[dict[str, Any]],
    domain_order: list[str],
) -> dict[str, tuple[float, float]]:
    """Deterministic domain-clustered 2D layout `(x, y)` in `[0, 1]`."""
    by_domain: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for node in nodes_meta:
        by_domain[node["domain"]].append(node)

    n_domains = len(domain_order)
    if n_domains == 0:
        return {}

    domain_centers: dict[str, tuple[float, float]] = {}
    if n_domains == 1:
        domain_centers[domain_order[0]] = (0.5, 0.5)
    else:
        for i, dom in enumerate(domain_order):
            angle = i * GOLDEN_ANGLE
            radius = 0.36 * math.sqrt((i + 0.5) / n_domains)
            cx = 0.5 + radius * math.cos(angle)
            cy = 0.5 + radius * math.sin(angle)
            domain_centers[dom] = (cx, cy)

    coords: dict[str, tuple[float, float]] = {}
    spread_scale = 1.0 / max(1.0, math.sqrt(n_domains) * 0.65)
    for dom in domain_order:
        cx, cy = domain_centers[dom]
        items = sorted(
            by_domain[dom],
            key=lambda n: (
                n["depth"] is None,
                n["depth"] if n["depth"] is not None else 999,
                n["cluster_id"],
                -n["pagerank"],
                n["url"],
            ),
        )
        m = len(items)
        if m == 1:
            coords[items[0]["url"]] = (round(min(0.97, max(0.03, cx)), 6), round(min(0.97, max(0.03, cy)), 6))
            continue

        max_cluster_r = min(0.16, (0.045 + 0.022 * math.sqrt(m)) * spread_scale)
        for j, node in enumerate(items):
            if j == 0 and node["depth"] == 0:
                px, py = cx, cy
            else:
                depth_val = node["depth"] if node["depth"] is not None else 4
                depth_factor = 0.25 + 0.75 * min(1.0, (depth_val + 0.5) / 4.5)
                r = max_cluster_r * depth_factor * math.sqrt((j + 0.5) / m)
                theta = j * GOLDEN_ANGLE + (node["cluster_id"] * 0.45)
                px = cx + r * math.cos(theta)
                py = cy + r * math.sin(theta)
            px = round(min(0.97, max(0.03, px)), 6)
            py = round(min(0.97, max(0.03, py)), 6)
            coords[node["url"]] = (px, py)
    return coords


def build_web_payload(
    store_path: str | Path = DEFAULT_DB_PATH,
    *,
    niche: str | None = None,
    max_nodes: int = 2500,
) -> dict[str, Any]:
    """Build the JSON payload `{niches, niche, stats, nodes, edges, domains, gaps}` for `/api/web.json`."""
    store, owns_store = _open_store(store_path)
    empty_payload: dict[str, Any] = {
        "niches": [],
        "niche": niche or "",
        "stats": {
            "total_nodes": 0,
            "total_edges": 0,
            "total_domains": 0,
            "orphan_count": 0,
            "gap_count": 0,
            "edit_event_count": 0,
            "edge_counts_by_type": {et: 0 for et in EDGE_TYPES},
            "archetype_counts": {},
        },
        "nodes": [],
        "edges": [],
        "domains": [],
        "gaps": [],
    }
    if store is None:
        return empty_payload

    try:
        all_versions = store.list_latest_clean_versions(niche=None) or []
        all_domains = store.list_domains(niche=None) or []
        all_edits = store.list_edit_events(niche=None, clean_only=False) or []

        niche_set: set[str] = set()
        for row in all_versions:
            n_val = str(_field(row, "niche") or "").strip()
            if n_val:
                niche_set.add(n_val)
        for row in all_domains:
            n_val = str(_field(row, "niche") or "").strip()
            if n_val:
                niche_set.add(n_val)
        for row in all_edits:
            n_val = str(_field(row, "niche") or "").strip()
            if n_val:
                niche_set.add(n_val)

        niches = sorted(niche_set)
        active_niche = str(niche).strip() if niche and str(niche).strip() else (niches[0] if niches else "")
        if not active_niche:
            empty_payload["niches"] = niches
            return empty_payload

        raw_versions = store.list_latest_clean_versions(niche=active_niche) or []
        versions = [
            v
            for v in raw_versions
            if not is_excluded_domain_or_url(_field(v, "url")) and not is_excluded_domain_or_url(_field(v, "domain"))
        ]
        if not versions:
            empty_payload["niches"] = niches
            empty_payload["niche"] = active_niche
            return empty_payload

        features_by_url = compute_category_web_features(store, niche=active_niche)
        raw_edges = store.list_edges(niche=active_niche) or []
        raw_domains = store.list_domains(niche=active_niche) or []
        raw_edits = store.list_edit_events(niche=active_niche, clean_only=False) or []

        domain_info: dict[str, dict[str, Any]] = {}
        for drow in raw_domains:
            dom = _normalize_host(_field(drow, "domain"))
            if not dom or is_excluded_domain_or_url(dom):
                continue
            domain_info[dom] = {
                "domain": dom,
                "archetype": str(_field(drow, "archetype") or _field(drow, "domain_archetype") or classify_domain_archetype(dom)),
                "best_rank": _field(drow, "best_rank") or _field(drow, "real_best_rank"),
                "cc_pagerank": _field(drow, "cc_pagerank"),
            }

        # Map SERP ranks and incoming/outgoing anchors from raw edges
        serp_best_rank_by_url: dict[str, int] = {}
        serp_query_ranks: dict[str, list[tuple[int, str]]] = defaultdict(list)
        incoming_anchors_map: dict[str, list[dict[str, str]]] = defaultdict(list)
        outgoing_anchors_map: dict[str, list[dict[str, str]]] = defaultdict(list)

        for edge in raw_edges:
            src = _canonicalize_url(_field(edge, "source_url") or _field(edge, "source") or "")
            dst = _canonicalize_url(_field(edge, "target_url") or _field(edge, "target") or _field(edge, "url") or "")
            etype = str(_field(edge, "edge_type") or "")
            anchor = " ".join(str(_field(edge, "anchor") or _field(edge, "anchor_text") or "").split())

            if is_excluded_domain_or_url(src) or is_excluded_domain_or_url(dst):
                continue

            if etype == "serp_rank" and dst:
                rank_val = _extract_rank_from_edge(edge)
                q_text = anchor or str(_field(edge, "query") or "")
                if not q_text and src.startswith("serp:"):
                    q_text = src[5:]
                if rank_val is not None:
                    prev_r = serp_best_rank_by_url.get(dst)
                    if prev_r is None or rank_val < prev_r:
                        serp_best_rank_by_url[dst] = rank_val
                if q_text:
                    serp_query_ranks[q_text].append((rank_val if rank_val is not None else 999, dst))
            elif etype in {"internal_body", "internal_nav", "cross_domain"} and src and dst:
                if len(incoming_anchors_map[dst]) < 30:
                    incoming_anchors_map[dst].append({"source": src, "anchor": anchor, "edge_type": etype})
                if len(outgoing_anchors_map[src]) < 30:
                    outgoing_anchors_map[src].append({"target": dst, "anchor": anchor, "edge_type": etype})

        # Collect edit events per URL
        edits_by_url: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for ev in raw_edits:
            eu = _canonicalize_url(_field(ev, "url") or _field(ev, "page_url") or "")
            if not eu or is_excluded_domain_or_url(eu):
                continue
            delta = _field(ev, "rank_delta")
            if delta is None:
                delta = _field(ev, "delta")
            if delta is None:
                rb = _field(ev, "rank_before")
                ra = _field(ev, "rank_after")
                if rb is not None and ra is not None:
                    try:
                        delta = int(rb) - int(ra)
                    except (TypeError, ValueError):
                        delta = None
            edits_by_url[eu].append(
                {
                    "timestamp": str(
                        _field(ev, "edit_detected_date")
                        or _field(ev, "detected_at")
                        or _field(ev, "t2_date")
                        or _field(ev, "created_at")
                        or _field(ev, "timestamp")
                        or _field(ev, "snapshot_id")
                        or ""
                    ),
                    "snapshot_id": str(_field(ev, "snapshot_id") or _field(ev, "after_snapshot_id") or ""),
                    "edit_type": str(
                        _field(ev, "edit_category")
                        or _field(ev, "edit_type")
                        or _field(ev, "change_type")
                        or "content_edit"
                    ),
                    "rank_delta": float(delta) if isinstance(delta, (int, float)) and not isinstance(delta, bool) else None,
                    "summary": str(_field(ev, "summary") or _field(ev, "reason") or _field(ev, "diff_summary") or ""),
                }
            )

        # Deduplicate versions by canonical URL and prepare candidate nodes
        version_by_url: dict[str, Any] = {}
        for v in versions:
            u = _canonicalize_url(_field(v, "url", ""))
            if u and u not in version_by_url:
                version_by_url[u] = v

        candidates: list[dict[str, Any]] = []
        for u, v in version_by_url.items():
            dom = _normalize_host(_field(v, "domain")) or _normalize_host(u)
            if not dom or is_excluded_domain_or_url(dom):
                continue
            feat = features_by_url.get(u, {})
            dmeta = domain_info.get(dom, {})
            arch = str(feat.get("domain_archetype") or dmeta.get("archetype") or classify_domain_archetype(dom))
            real_rank = serp_best_rank_by_url.get(u)
            if real_rank is None:
                raw_vr = _field(v, "real_best_rank")
                if isinstance(raw_vr, (int, float)) and not isinstance(raw_vr, bool):
                    real_rank = int(raw_vr)
            cc_pr = _field(v, "cc_pagerank")
            if cc_pr is None:
                cc_pr = dmeta.get("cc_pagerank")
            ev_list = edits_by_url.get(u, [])
            last_delta = ev_list[-1]["rank_delta"] if ev_list else None
            candidates.append(
                {
                    "url": u,
                    "domain": dom,
                    "archetype": arch,
                    "title": str(_field(v, "title") or _field(v, "h1") or u),
                    "word_count": int(_field(v, "word_count") or 0),
                    "pagerank": float(feat.get("cat_internal_pagerank") or 0.0),
                    "cc_pagerank": float(cc_pr) if isinstance(cc_pr, (int, float)) and not isinstance(cc_pr, bool) else None,
                    "depth": feat.get("link_depth"),
                    "orphan": bool(feat.get("orphan", False)),
                    "real_best_rank": real_rank,
                    "edit_count": len(ev_list),
                    "last_rank_delta": last_delta,
                    "cluster_id": int(feat.get("cluster_id") or 0),
                    "incoming_anchors": incoming_anchors_map.get(u, []),
                    "outgoing_anchors": outgoing_anchors_map.get(u, []),
                    "outgoing_count": int(feat.get("outgoing_count") or len(outgoing_anchors_map.get(u, []))),
                    "site_focus": float(feat.get("site_focus") or 0.0),
                    "site_radius": float(feat.get("site_radius") or 0.0),
                    "cannibalization_score": float(feat.get("cannibalization_score") or 0.0),
                    "cross_domain_inlinks": int(feat.get("cat_cross_domain_inlinks") or 0),
                    "cluster_coverage": float(feat.get("category_cluster_coverage") or 0.0),
                    "edit_history": ev_list,
                }
            )

        candidates.sort(
            key=lambda n: (
                n["real_best_rank"] is None,
                n["real_best_rank"] or 999999,
                -n["pagerank"],
                -n["word_count"],
                n["url"],
            )
        )
        if max_nodes > 0:
            candidates = candidates[:max_nodes]

        # Order domains deterministically for clustered 2D layout
        domain_pages_grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for n in candidates:
            domain_pages_grouped[n["domain"]].append(n)

        def _domain_sort_key(dom: str) -> tuple:
            ranks = [p["real_best_rank"] for p in domain_pages_grouped[dom] if p["real_best_rank"] is not None]
            d_rank = domain_info.get(dom, {}).get("best_rank")
            best_r = min(ranks) if ranks else d_rank
            return (best_r is None, best_r or 999999, -len(domain_pages_grouped[dom]), dom)

        domain_order = sorted(domain_pages_grouped.keys(), key=_domain_sort_key)
        coords = _compute_layout(candidates, domain_order)

        nodes: list[dict[str, Any]] = []
        node_id_by_url: dict[str, int] = {}
        for idx, item in enumerate(candidates):
            x, y = coords.get(item["url"], (0.5, 0.5))
            node_id_by_url[item["url"]] = idx
            nodes.append(
                {
                    "id": idx,
                    "url": item["url"],
                    "domain": item["domain"],
                    "archetype": item["archetype"],
                    "title": item["title"],
                    "word_count": item["word_count"],
                    "pagerank": item["pagerank"],
                    "cc_pagerank": item["cc_pagerank"],
                    "depth": item["depth"],
                    "orphan": item["orphan"],
                    "real_best_rank": item["real_best_rank"],
                    "edit_count": item["edit_count"],
                    "last_rank_delta": item["last_rank_delta"],
                    "cluster_id": item["cluster_id"],
                    "x": x,
                    "y": y,
                    "incoming_anchors": item["incoming_anchors"],
                    "outgoing_anchors": item["outgoing_anchors"],
                    "outgoing_count": item["outgoing_count"],
                    "site_focus": item["site_focus"],
                    "site_radius": item["site_radius"],
                    "cannibalization_score": item["cannibalization_score"],
                    "cross_domain_inlinks": item["cross_domain_inlinks"],
                    "cluster_coverage": item["cluster_coverage"],
                    "edit_history": item["edit_history"],
                }
            )

        # Build edges for all 5 layers
        edges_out: list[dict[str, Any]] = []
        seen_render_edges: set[tuple[int, int, str]] = set()
        edge_counts_by_type: Counter[str] = Counter()

        for edge in raw_edges:
            src = _canonicalize_url(_field(edge, "source_url") or _field(edge, "source") or "")
            dst = _canonicalize_url(_field(edge, "target_url") or _field(edge, "target") or _field(edge, "url") or "")
            etype = str(_field(edge, "edge_type") or "")
            anchor = " ".join(str(_field(edge, "anchor") or _field(edge, "anchor_text") or "").split())
            weight = float(_field(edge, "weight") or 1.0)
            if etype == "serp_rank":
                continue
            if src in node_id_by_url and dst in node_id_by_url and src != dst:
                sid = node_id_by_url[src]
                tid = node_id_by_url[dst]
                key = (sid, tid, etype)
                if key not in seen_render_edges:
                    seen_render_edges.add(key)
                    edge_counts_by_type[etype] += 1
                    edges_out.append(
                        {
                            "source": sid,
                            "target": tid,
                            "source_url": src,
                            "target_url": dst,
                            "edge_type": etype,
                            "anchor": anchor,
                            "weight": weight,
                        }
                    )

        # Renderable serp_rank edges: connect co-ranking pages per query (or direct edges if both are URLs)
        for edge in raw_edges:
            if str(_field(edge, "edge_type") or "") != "serp_rank":
                continue
            src = _canonicalize_url(_field(edge, "source_url") or _field(edge, "source") or "")
            dst = _canonicalize_url(_field(edge, "target_url") or _field(edge, "target") or _field(edge, "url") or "")
            if src in node_id_by_url and dst in node_id_by_url and src != dst:
                sid = node_id_by_url[src]
                tid = node_id_by_url[dst]
                key = (sid, tid, "serp_rank")
                if key not in seen_render_edges:
                    seen_render_edges.add(key)
                    edge_counts_by_type["serp_rank"] += 1
                    edges_out.append(
                        {
                            "source": sid,
                            "target": tid,
                            "source_url": src,
                            "target_url": dst,
                            "edge_type": "serp_rank",
                            "anchor": str(_field(edge, "anchor") or ""),
                            "weight": float(_field(edge, "weight") or 1.0),
                        }
                    )

        for q_text, ranked_list in serp_query_ranks.items():
            ranked_kept = [
                (r, u)
                for r, u in sorted(ranked_list, key=lambda x: (x[0], x[1]))
                if u in node_id_by_url
            ]
            # Deduplicate URLs per query while keeping best rank
            seen_qu: set[str] = set()
            deduped_q: list[tuple[int, str]] = []
            for r, u in ranked_kept:
                if u not in seen_qu:
                    seen_qu.add(u)
                    deduped_q.append((r, u))
            for k in range(len(deduped_q) - 1):
                r1, u1 = deduped_q[k]
                _r2, u2 = deduped_q[k + 1]
                sid = node_id_by_url[u1]
                tid = node_id_by_url[u2]
                key = (sid, tid, "serp_rank")
                if key not in seen_render_edges:
                    seen_render_edges.add(key)
                    edge_counts_by_type["serp_rank"] += 1
                    edges_out.append(
                        {
                            "source": sid,
                            "target": tid,
                            "source_url": u1,
                            "target_url": u2,
                            "edge_type": "serp_rank",
                            "anchor": f"{q_text} (#{r1})",
                            "weight": round(1.0 / max(1, k + 1), 4),
                        }
                    )

        # Build Category Gaps (semantic clusters with >= 3 distinct domains)
        cluster_nodes: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for n in nodes:
            cluster_nodes[n["cluster_id"]].append(n)

        gaps: list[dict[str, Any]] = []
        for cid, c_items in cluster_nodes.items():
            doms = sorted({n["domain"] for n in c_items})
            if len(doms) < 3:
                continue
            term_counts: Counter[str] = Counter()
            for n in c_items:
                for tok in set(tokenize_for_search(n["title"])):
                    term_counts[tok] += 1
            top_terms = [t for t, _ in term_counts.most_common(3)]
            label = " / ".join(top_terms) if top_terms else f"Topic Cluster {cid}"
            gaps.append(
                {
                    "cluster_id": cid,
                    "label": label,
                    "domain_count": len(doms),
                    "page_count": len(c_items),
                    "domains": doms,
                    "sample_urls": [n["url"] for n in c_items[:5]],
                }
            )
        gaps.sort(key=lambda g: (-g["domain_count"], -g["page_count"], g["cluster_id"]))

        # Build domain summary table
        domains_out: list[dict[str, Any]] = []
        archetype_counts: Counter[str] = Counter()
        for dom in domain_order:
            items = domain_pages_grouped[dom]
            dmeta = domain_info.get(dom, {})
            arch = items[0]["archetype"] if items else str(dmeta.get("archetype") or classify_domain_archetype(dom))
            archetype_counts[arch] += 1
            ranks = [n["real_best_rank"] for n in items if n["real_best_rank"] is not None]
            best_rank = min(ranks) if ranks else dmeta.get("best_rank")
            cc_vals = [n["cc_pagerank"] for n in items if n["cc_pagerank"] is not None]
            cc_pr = cc_vals[0] if cc_vals else dmeta.get("cc_pagerank")
            domains_out.append(
                {
                    "domain": dom,
                    "archetype": arch,
                    "page_count": len(items),
                    "orphan_count": sum(1 for n in items if n["orphan"]),
                    "best_rank": best_rank,
                    "cc_pagerank": cc_pr,
                    "avg_site_focus": round(sum(n["site_focus"] for n in items) / max(1, len(items)), 4),
                    "cluster_coverage": round(items[0]["cluster_coverage"], 4) if items else 0.0,
                    "avg_pagerank": round(sum(n["pagerank"] for n in items) / max(1, len(items)), 6),
                }
            )

        store_stats = {}
        try:
            raw_stats = store.stats(niche=active_niche)
            if isinstance(raw_stats, Mapping):
                store_stats = dict(raw_stats)
        except Exception:  # noqa: BLE001
            store_stats = {}

        stats = {
            **store_stats,
            "niche": active_niche,
            "total_nodes": len(nodes),
            "total_edges": len(edges_out),
            "total_domains": len(domains_out),
            "orphan_count": sum(1 for n in nodes if n["orphan"]),
            "gap_count": len(gaps),
            "edit_event_count": sum(n["edit_count"] for n in nodes),
            "edge_counts_by_type": {et: int(edge_counts_by_type.get(et, 0)) for et in EDGE_TYPES},
            "archetype_counts": dict(archetype_counts),
        }

        return {
            "niches": niches,
            "niche": active_niche,
            "stats": stats,
            "nodes": nodes,
            "edges": edges_out,
            "domains": domains_out,
            "gaps": gaps,
        }
    finally:
        if owns_store and hasattr(store, "close"):
            store.close()


# ---------------------------------------------------------------------------
# HTML / CSS / JS Assets (STRICT_CSP compliant: zero inline script or style)
# ---------------------------------------------------------------------------


def render_web_html() -> str:
    """Render the Category Web Explorer HTML5 shell (zero inline scripts or styles)."""
    archetype_chips = "".join(
        f'<label class="cw-chip cw-chip-{arch}" data-arch="{arch}">'
        f'<input type="checkbox" class="cw-arch-cb" value="{arch}" checked>'
        f'<span class="cw-dot cw-dot-{arch}"></span>'
        f'<span>{arch.replace("_", " ")}</span>'
        "</label>"
        for arch in ARCHETYPES
    )
    edge_checks = "".join(
        f'<label class="cw-edge-toggle">'
        f'<input type="checkbox" class="cw-edge-cb" value="{etype}"'
        f'{" checked" if etype in {"internal_body", "cross_domain", "semantic_knn"} else ""}>'
        f'<span class="cw-edge-swatch cw-edge-{etype}"></span>'
        f"<span>{etype}</span>"
        "</label>"
        for etype in EDGE_TYPES
    )
    highlight_options = "".join(
        f'<option value="{key}">{label}</option>' for key, label in HIGHLIGHT_MODES
    )
    return (
        "<!doctype html>"
        '<html lang="en">'
        "<head>"
        '<meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="color-scheme" content="dark">'
        "<title>Category Web Explorer | Ranksim</title>"
        '<link rel="stylesheet" href="/static/web.css">'
        '<script src="/static/web.js" defer></script>'
        "</head>"
        '<body class="cw-body">'
        '<header class="cw-topbar">'
        '<div class="cw-brand-group">'
        '<a class="cw-brand" href="/"><span class="cw-brand-mark" aria-hidden="true"></span>Ranksim</a>'
        '<nav class="cw-nav" aria-label="Primary">'
        '<a href="/">Projects</a>'
        '<a href="/web" class="active" aria-current="page">Category Web</a>'
        "</nav>"
        "</div>"
        '<div class="cw-controls">'
        '<label class="cw-field">'
        '<span class="cw-label">Niche</span>'
        '<select id="niche-select" aria-label="Niche"></select>'
        "</label>"
        '<label class="cw-field">'
        '<span class="cw-label">Highlight</span>'
        f'<select id="highlight-mode" aria-label="Highlight mode">{highlight_options}</select>'
        "</label>"
        '<label class="cw-field cw-search-wrap">'
        '<span class="cw-label">Search</span>'
        '<input id="web-search" type="search" placeholder="Filter URL, domain, or title..." aria-label="Search URL or domain">'
        "</label>"
        '<div class="cw-zoom-group" role="group" aria-label="Zoom controls">'
        '<button type="button" id="zoom-in" class="cw-btn" title="Zoom in">+</button>'
        '<button type="button" id="zoom-out" class="cw-btn" title="Zoom out">-</button>'
        '<button type="button" id="zoom-reset" class="cw-btn">Reset</button>'
        "</div>"
        "</div>"
        "</header>"
        '<section class="cw-toolbar" aria-label="Graph filters">'
        '<div class="cw-filter-group">'
        '<span class="cw-group-label">Archetypes</span>'
        f'<div class="cw-chips" id="archetype-filters">{archetype_chips}</div>'
        "</div>"
        '<div class="cw-filter-group">'
        '<span class="cw-group-label">Edge Layers</span>'
        f'<div class="cw-edges" id="edge-filters">{edge_checks}</div>'
        "</div>"
        '<div class="cw-stats-pill" id="web-stats" aria-live="polite">Loading...</div>'
        "</section>"
        '<main class="cw-workspace">'
        '<div class="cw-stage" id="web-stage">'
        '<canvas id="web-canvas" aria-label="Category Web network graph"></canvas>'
        '<div id="node-tooltip" class="cw-tooltip" hidden></div>'
        '<div id="empty-banner" class="cw-empty" hidden>'
        "<h2>No Category Web snapshots yet</h2>"
        "<p>Crawl a niche into WebStore to explore pages, internal links, cross-domain authority, and topic gaps.</p>"
        "</div>"
        '<footer class="cw-legend" id="web-legend">'
        '<span class="cw-leg-item"><span class="cw-ring cw-ring-orphan"></span>Orphan page</span>'
        '<span class="cw-leg-item"><span class="cw-ring cw-ring-win"></span>Winning edit (+rank)</span>'
        '<span class="cw-leg-item"><span class="cw-ring cw-ring-loss"></span>Losing edit (-rank)</span>'
        '<span class="cw-leg-item"><span class="cw-ring cw-ring-gap"></span>Category gap cluster (&ge;3 domains)</span>'
        '<span class="cw-leg-hint">Scroll to zoom · Drag to pan · Click node to inspect</span>'
        "</footer>"
        "</div>"
        '<aside class="cw-drawer" id="inspector-drawer" aria-label="Node and category inspector">'
        '<div class="cw-drawer-section">'
        '<div class="cw-drawer-head"><h2>Inspector</h2><span id="selected-badge" class="cw-pill">Overview</span></div>'
        '<div id="node-empty-msg" class="cw-muted">Click any node on the canvas to inspect its metrics, incoming/outgoing anchors, and edit timeline.</div>'
        '<div id="node-details" hidden>'
        '<h3 id="node-title" class="cw-node-title"></h3>'
        '<a id="node-url" class="cw-node-url" target="_blank" rel="noopener noreferrer"></a>'
        '<dl class="cw-metrics" id="node-metrics"></dl>'
        '<div class="cw-subblock"><h4>Incoming anchors</h4><ul id="incoming-anchors" class="cw-list"></ul></div>'
        '<div class="cw-subblock"><h4>Outgoing anchors</h4><ul id="outgoing-anchors" class="cw-list"></ul></div>'
        '<div class="cw-subblock"><h4>Edit history timeline</h4><ul id="edit-timeline" class="cw-timeline"></ul></div>'
        "</div>"
        "</div>"
        '<div class="cw-drawer-section">'
        '<div class="cw-drawer-head"><h2>Category Gaps</h2><span id="gaps-count" class="cw-pill">0</span></div>'
        '<ul id="gaps-list" class="cw-gaps"></ul>'
        "</div>"
        '<div class="cw-drawer-section">'
        '<div class="cw-drawer-head"><h2>Domains</h2><span id="domains-count" class="cw-pill">0</span></div>'
        '<div class="cw-table-wrap">'
        '<table class="cw-table">'
        "<thead><tr><th>Domain</th><th>Type</th><th>Pages</th><th>Best</th><th>Focus</th></tr></thead>"
        '<tbody id="domains-tbody"></tbody>'
        "</table>"
        "</div>"
        "</div>"
        "</aside>"
        "</main>"
        "</body>"
        "</html>"
    )


WEB_CSS = """
:root {
  color-scheme: dark;
  --cw-bg: #0b1120;
  --cw-surface: #0f172a;
  --cw-surface-2: #1e293b;
  --cw-surface-3: #263449;
  --cw-border: #334155;
  --cw-ink: #f8fafc;
  --cw-ink-2: #cbd5e1;
  --cw-muted: #94a3b8;
  --cw-emerald: #10b981;
  --cw-emerald-bright: #34d399;
  --cw-sky: #38bdf8;
  --cw-violet: #a78bfa;
  --cw-amber: #f59e0b;
  --cw-pink: #f472b6;
  --cw-red: #ef4444;
}
* { box-sizing: border-box; }
html, body.cw-body {
  margin: 0;
  padding: 0;
  height: 100%;
  background: var(--cw-bg);
  color: var(--cw-ink);
  font: 14px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  overflow: hidden;
}
.cw-body {
  display: flex;
  flex-direction: column;
}
.cw-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 10px 18px;
  background: var(--cw-surface);
  border-bottom: 1px solid var(--cw-border);
  flex-wrap: wrap;
}
.cw-brand-group {
  display: flex;
  align-items: center;
  gap: 18px;
}
.cw-brand {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-weight: 700;
  font-size: 16px;
  color: var(--cw-ink);
  text-decoration: none;
}
.cw-brand-mark {
  width: 18px;
  height: 18px;
  border-radius: 4px;
  background: linear-gradient(135deg, var(--cw-emerald), var(--cw-sky));
}
.cw-nav {
  display: flex;
  gap: 6px;
}
.cw-nav a {
  padding: 6px 12px;
  border-radius: 6px;
  color: var(--cw-muted);
  text-decoration: none;
  font-weight: 600;
  font-size: 13px;
}
.cw-nav a:hover {
  color: var(--cw-ink);
  background: var(--cw-surface-2);
}
.cw-nav a.active {
  color: var(--cw-emerald-bright);
  background: rgba(16, 185, 129, 0.14);
  border: 1px solid rgba(16, 185, 129, 0.35);
}
.cw-controls {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.cw-field {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.cw-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--cw-muted);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}
.cw-controls select,
.cw-controls input[type="search"] {
  background: var(--cw-surface-2);
  color: var(--cw-ink);
  border: 1px solid var(--cw-border);
  border-radius: 7px;
  padding: 6px 10px;
  font-size: 13px;
  min-width: 150px;
}
.cw-controls input[type="search"] {
  min-width: 220px;
}
.cw-controls select:focus-visible,
.cw-controls input:focus-visible,
.cw-btn:focus-visible {
  outline: 2px solid var(--cw-emerald);
  outline-offset: 1px;
}
.cw-zoom-group {
  display: inline-flex;
  gap: 4px;
}
.cw-btn {
  background: var(--cw-surface-2);
  color: var(--cw-ink-2);
  border: 1px solid var(--cw-border);
  border-radius: 7px;
  padding: 6px 10px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}
.cw-btn:hover {
  background: var(--cw-surface-3);
  color: var(--cw-ink);
  border-color: var(--cw-emerald);
}
.cw-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 8px 18px;
  background: rgba(15, 23, 42, 0.92);
  border-bottom: 1px solid var(--cw-border);
  flex-wrap: wrap;
}
.cw-filter-group {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.cw-group-label {
  font-size: 11px;
  font-weight: 700;
  color: var(--cw-muted);
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
.cw-chips, .cw-edges {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.cw-chip, .cw-edge-toggle {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border-radius: 999px;
  background: var(--cw-surface-2);
  border: 1px solid var(--cw-border);
  font-size: 12px;
  color: var(--cw-ink-2);
  cursor: pointer;
  user-select: none;
}
.cw-chip input, .cw-edge-toggle input {
  accent-color: var(--cw-emerald);
  margin: 0;
}
.cw-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.cw-dot-vendor { background: var(--cw-emerald); }
.cw-dot-local_service { background: var(--cw-sky); }
.cw-dot-editorial { background: var(--cw-violet); }
.cw-dot-directory { background: var(--cw-amber); }
.cw-dot-forum { background: var(--cw-pink); }
.cw-edge-swatch {
  width: 14px;
  height: 3px;
  border-radius: 2px;
}
.cw-edge-internal_body { background: var(--cw-emerald-bright); }
.cw-edge-internal_nav { background: var(--cw-muted); }
.cw-edge-cross_domain { background: var(--cw-sky); }
.cw-edge-serp_rank { background: var(--cw-amber); }
.cw-edge-semantic_knn { background: var(--cw-violet); }
.cw-stats-pill {
  font-size: 12px;
  font-weight: 600;
  color: var(--cw-emerald-bright);
  background: rgba(16, 185, 129, 0.12);
  border: 1px solid rgba(16, 185, 129, 0.28);
  border-radius: 999px;
  padding: 3px 10px;
  font-variant-numeric: tabular-nums;
}
.cw-workspace {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 390px;
}
.cw-stage {
  position: relative;
  min-width: 0;
  min-height: 0;
  background: radial-gradient(circle at 50% 45%, #131d36 0%, #0b1120 75%);
  overflow: hidden;
}
#web-canvas {
  display: block;
  width: 100%;
  height: 100%;
  cursor: grab;
}
#web-canvas.dragging { cursor: grabbing; }
.cw-tooltip {
  position: absolute;
  pointer-events: none;
  background: rgba(15, 23, 42, 0.96);
  border: 1px solid var(--cw-emerald);
  border-radius: 8px;
  padding: 6px 10px;
  font-size: 12px;
  color: var(--cw-ink);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45);
  max-width: 300px;
  z-index: 10;
}
.cw-empty {
  position: absolute;
  inset: 0;
  display: grid;
  place-content: center;
  text-align: center;
  padding: 24px;
  color: var(--cw-muted);
}
.cw-empty h2 {
  margin: 0 0 6px;
  color: var(--cw-ink);
  font-size: 18px;
}
.cw-legend {
  position: absolute;
  left: 14px;
  right: 14px;
  bottom: 12px;
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
  padding: 7px 12px;
  background: rgba(15, 23, 42, 0.86);
  border: 1px solid var(--cw-border);
  border-radius: 8px;
  font-size: 12px;
  color: var(--cw-ink-2);
  pointer-events: none;
}
.cw-leg-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.cw-ring {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  display: inline-block;
}
.cw-ring-orphan { border: 2px dashed var(--cw-amber); }
.cw-ring-win { border: 2px solid var(--cw-emerald-bright); }
.cw-ring-loss { border: 2px solid var(--cw-red); }
.cw-ring-gap { border: 2px solid var(--cw-violet); }
.cw-leg-hint {
  margin-left: auto;
  color: var(--cw-muted);
}
.cw-drawer {
  background: var(--cw-surface);
  border-left: 1px solid var(--cw-border);
  overflow-y: auto;
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.cw-drawer-section {
  background: var(--cw-surface-2);
  border: 1px solid var(--cw-border);
  border-radius: 10px;
  padding: 12px;
}
.cw-drawer-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}
.cw-drawer-head h2 {
  margin: 0;
  font-size: 14px;
  font-weight: 700;
  color: var(--cw-ink);
}
.cw-pill {
  font-size: 11px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--cw-surface-3);
  color: var(--cw-emerald-bright);
  border: 1px solid rgba(16, 185, 129, 0.3);
}
.cw-muted {
  color: var(--cw-muted);
  font-size: 13px;
}
.cw-node-title {
  margin: 0 0 4px;
  font-size: 14px;
  color: var(--cw-ink);
}
.cw-node-url {
  display: block;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11.5px;
  color: var(--cw-emerald-bright);
  word-break: break-all;
  margin-bottom: 10px;
}
.cw-metrics {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px 10px;
  margin: 0 0 12px;
  font-size: 12px;
}
.cw-metrics dt {
  color: var(--cw-muted);
  font-size: 11px;
}
.cw-metrics dd {
  margin: 0;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.cw-subblock {
  border-top: 1px solid var(--cw-border);
  padding-top: 8px;
  margin-top: 8px;
}
.cw-subblock h4 {
  margin: 0 0 6px;
  font-size: 12px;
  color: var(--cw-ink-2);
}
.cw-list, .cw-timeline, .cw-gaps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 5px;
  font-size: 12px;
  max-height: 160px;
  overflow-y: auto;
}
.cw-list li, .cw-timeline li, .cw-gaps li {
  background: var(--cw-surface);
  border: 1px solid var(--cw-border);
  border-radius: 6px;
  padding: 5px 8px;
  word-break: break-word;
}
.cw-delta-pos { color: var(--cw-emerald-bright); font-weight: 700; }
.cw-delta-neg { color: var(--cw-red); font-weight: 700; }
.cw-table-wrap {
  max-height: 240px;
  overflow: auto;
}
.cw-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.cw-table th, .cw-table td {
  padding: 5px 6px;
  border-bottom: 1px solid var(--cw-border);
  text-align: left;
  font-variant-numeric: tabular-nums;
}
.cw-table th {
  color: var(--cw-muted);
  font-size: 11px;
  position: sticky;
  top: 0;
  background: var(--cw-surface-2);
}
.cw-table tbody tr {
  cursor: pointer;
}
.cw-table tbody tr:hover {
  background: var(--cw-surface-3);
}
@media (max-width: 980px) {
  html, body.cw-body { overflow: auto; }
  .cw-workspace { grid-template-columns: minmax(0, 1fr); }
  .cw-stage { min-height: 460px; }
  .cw-drawer { border-left: 0; border-top: 1px solid var(--cw-border); }
}
"""

WEB_JS = """
(function () {
  'use strict';

  var ARCH_COLORS = {
    vendor: '#10b981',
    local_service: '#38bdf8',
    editorial: '#a78bfa',
    directory: '#f59e0b',
    forum: '#f472b6'
  };

  var EDGE_COLORS = {
    internal_body: 'rgba(52, 211, 153, 0.45)',
    internal_nav: 'rgba(148, 163, 184, 0.22)',
    cross_domain: 'rgba(56, 189, 248, 0.55)',
    serp_rank: 'rgba(251, 191, 36, 0.50)',
    semantic_knn: 'rgba(167, 139, 250, 0.36)'
  };

  var state = {
    payload: null,
    selectedId: null,
    hoverId: null,
    zoom: 1.0,
    panX: 0,
    panY: 0,
    isDragging: false,
    dragMoved: false,
    dragStartX: 0,
    dragStartY: 0,
    panStartX: 0,
    panStartY: 0,
    visibleIds: new Set(),
    gapClusters: new Set()
  };

  var canvas = document.getElementById('web-canvas');
  var ctx = canvas ? canvas.getContext('2d') : null;
  var stage = document.getElementById('web-stage');
  var tooltip = document.getElementById('node-tooltip');
  var nicheSelect = document.getElementById('niche-select');
  var highlightSelect = document.getElementById('highlight-mode');
  var searchInput = document.getElementById('web-search');

  function clearEl(el) {
    if (!el) { return; }
    while (el.firstChild) { el.removeChild(el.firstChild); }
  }

  function safeHref(url) {
    if (typeof url !== 'string') { return '#'; }
    if (url.indexOf('https://') === 0 || url.indexOf('http://') === 0) { return url; }
    return '#';
  }

  function activeArchetypes() {
    var out = new Set();
    document.querySelectorAll('.cw-arch-cb').forEach(function (cb) {
      if (cb.checked) { out.add(cb.value); }
    });
    return out;
  }

  function activeEdges() {
    var out = new Set();
    document.querySelectorAll('.cw-edge-cb').forEach(function (cb) {
      if (cb.checked) { out.add(cb.value); }
    });
    return out;
  }

  function resizeCanvas() {
    if (!canvas || !stage || !ctx) { return; }
    var rect = stage.getBoundingClientRect();
    var dpr = window.devicePixelRatio || 1;
    var w = Math.max(300, Math.floor(rect.width));
    var h = Math.max(300, Math.floor(rect.height));
    canvas.width = Math.floor(w * dpr);
    canvas.height = Math.floor(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    draw();
  }

  function worldToScreen(nx, ny) {
    var rect = stage.getBoundingClientRect();
    var w = rect.width || 800;
    var h = rect.height || 600;
    var pad = 48;
    var spanW = Math.max(100, w - pad * 2);
    var spanH = Math.max(100, h - pad * 2);
    var baseX = pad + nx * spanW;
    var baseY = pad + ny * spanH;
    var cx = w / 2;
    var cy = h / 2;
    return {
      x: (baseX - cx) * state.zoom + cx + state.panX,
      y: (baseY - cy) * state.zoom + cy + state.panY
    };
  }

  function nodeRadius(node, mode) {
    var base = 4.2 + Math.min(10, Math.sqrt(Math.max(0, node.pagerank || 0)) * 24);
    if (mode === 'authority') {
      base = 4.5 + Math.min(13, Math.sqrt(Math.max(0, node.pagerank || 0)) * 34);
      if (node.real_best_rank && node.real_best_rank <= 10) { base += 2.0; }
    }
    return base * Math.min(1.6, Math.max(0.7, Math.sqrt(state.zoom)));
  }

  function computeVisible() {
    state.visibleIds = new Set();
    if (!state.payload || !Array.isArray(state.payload.nodes)) { return; }
    var archs = activeArchetypes();
    var q = (searchInput && searchInput.value ? searchInput.value : '').trim().toLowerCase();
    state.payload.nodes.forEach(function (node) {
      if (!archs.has(node.archetype)) { return; }
      if (q) {
        var hay = (String(node.url) + ' ' + String(node.domain) + ' ' + String(node.title)).toLowerCase();
        if (hay.indexOf(q) === -1) { return; }
      }
      state.visibleIds.add(node.id);
    });
  }

  function draw() {
    if (!canvas || !ctx || !stage) { return; }
    var rect = stage.getBoundingClientRect();
    var w = rect.width || 800;
    var h = rect.height || 600;
    ctx.clearRect(0, 0, w, h);

    var emptyBanner = document.getElementById('empty-banner');
    if (!state.payload || !state.payload.nodes || state.payload.nodes.length === 0) {
      if (emptyBanner) { emptyBanner.hidden = false; }
      return;
    }
    if (emptyBanner) { emptyBanner.hidden = true; }

    computeVisible();
    var mode = highlightSelect ? highlightSelect.value : 'authority';
    var enabledEdges = activeEdges();
    var nodes = state.payload.nodes;
    var edges = state.payload.edges || [];

    var pos = new Array(nodes.length);
    for (var i = 0; i < nodes.length; i++) {
      pos[nodes[i].id] = worldToScreen(nodes[i].x, nodes[i].y);
    }

    // Draw edges
    edges.forEach(function (edge) {
      if (!enabledEdges.has(edge.edge_type)) { return; }
      if (!state.visibleIds.has(edge.source) || !state.visibleIds.has(edge.target)) { return; }
      var a = pos[edge.source];
      var b = pos[edge.target];
      if (!a || !b) { return; }
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.strokeStyle = EDGE_COLORS[edge.edge_type] || 'rgba(148, 163, 184, 0.25)';
      ctx.lineWidth = edge.edge_type === 'cross_domain' ? 1.4 : 1.0;
      ctx.stroke();
    });

    // Draw nodes
    nodes.forEach(function (node) {
      if (!state.visibleIds.has(node.id)) { return; }
      var p = pos[node.id];
      if (!p) { return; }
      var r = nodeRadius(node, mode);
      var isGap = state.gapClusters.has(node.cluster_id);
      var dimmed = false;
      if (mode === 'orphans' && !node.orphan && (node.depth === null || node.depth < 3)) { dimmed = true; }
      if (mode === 'gaps' && !isGap) { dimmed = true; }
      if (mode === 'edits' && !node.edit_count) { dimmed = true; }

      ctx.save();
      ctx.globalAlpha = dimmed ? 0.22 : 0.96;

      // Edit halo (green/red)
      if (node.last_rank_delta !== null && node.last_rank_delta !== undefined && node.last_rank_delta !== 0) {
        ctx.beginPath();
        ctx.arc(p.x, p.y, r + 4.5, 0, Math.PI * 2);
        ctx.strokeStyle = node.last_rank_delta > 0 ? '#34d399' : '#ef4444';
        ctx.lineWidth = mode === 'edits' ? 3.0 : 1.8;
        ctx.stroke();
      }

      // Gap halo in gaps mode
      if (mode === 'gaps' && isGap) {
        ctx.beginPath();
        ctx.arc(p.x, p.y, r + 4.5, 0, Math.PI * 2);
        ctx.strokeStyle = '#a78bfa';
        ctx.lineWidth = 2.2;
        ctx.stroke();
      }

      // Orphan dashed ring
      if (node.orphan) {
        ctx.beginPath();
        ctx.setLineDash([4, 3]);
        ctx.arc(p.x, p.y, r + 3.0, 0, Math.PI * 2);
        ctx.strokeStyle = '#f59e0b';
        ctx.lineWidth = mode === 'orphans' ? 2.4 : 1.5;
        ctx.stroke();
        ctx.setLineDash([]);
      }

      // Main circle
      ctx.beginPath();
      ctx.arc(p.x, p.y, r, 0, Math.PI * 2);
      ctx.fillStyle = ARCH_COLORS[node.archetype] || '#10b981';
      ctx.fill();

      if (state.selectedId === node.id || state.hoverId === node.id) {
        ctx.strokeStyle = '#f8fafc';
        ctx.lineWidth = 2.2;
        ctx.stroke();
      }
      ctx.restore();
    });
  }

  function findNodeAt(clientX, clientY) {
    if (!canvas || !state.payload) { return null; }
    var rect = canvas.getBoundingClientRect();
    var mx = clientX - rect.left;
    var my = clientY - rect.top;
    var mode = highlightSelect ? highlightSelect.value : 'authority';
    var best = null;
    var bestDist = Infinity;

    state.payload.nodes.forEach(function (node) {
      if (!state.visibleIds.has(node.id)) { return; }
      var p = worldToScreen(node.x, node.y);
      var r = Math.max(8, nodeRadius(node, mode) + 4);
      var dx = mx - p.x;
      var dy = my - p.y;
      var d = Math.sqrt(dx * dx + dy * dy);
      if (d <= r && d < bestDist) {
        best = node;
        bestDist = d;
      }
    });
    return best;
  }

  function addMetricRow(dl, label, value) {
    var wrap = document.createElement('div');
    var dt = document.createElement('dt');
    dt.textContent = label;
    var dd = document.createElement('dd');
    dd.textContent = value;
    wrap.appendChild(dt);
    wrap.appendChild(dd);
    dl.appendChild(wrap);
  }

  function renderAnchorList(ul, items, dirKey) {
    clearEl(ul);
    if (!items || items.length === 0) {
      var empty = document.createElement('li');
      empty.textContent = 'None recorded';
      ul.appendChild(empty);
      return;
    }
    items.slice(0, 20).forEach(function (item) {
      var li = document.createElement('li');
      if (typeof item === 'string') {
        li.textContent = item;
      } else {
        var anchorText = item.anchor ? '"' + item.anchor + '"' : '(no anchor text)';
        var peer = item[dirKey] || item.source || item.target || '';
        li.textContent = '[' + (item.edge_type || '') + '] ' + anchorText + ' — ' + peer;
      }
      ul.appendChild(li);
    });
  }

  function inspectNode(node) {
    var emptyMsg = document.getElementById('node-empty-msg');
    var details = document.getElementById('node-details');
    var badge = document.getElementById('selected-badge');
    if (!node) {
      if (emptyMsg) { emptyMsg.hidden = false; }
      if (details) { details.hidden = true; }
      if (badge) { badge.textContent = 'Overview'; }
      return;
    }
    if (emptyMsg) { emptyMsg.hidden = true; }
    if (details) { details.hidden = false; }
    if (badge) { badge.textContent = node.archetype; }

    var titleEl = document.getElementById('node-title');
    if (titleEl) { titleEl.textContent = node.title || node.url; }
    var urlEl = document.getElementById('node-url');
    if (urlEl) {
      urlEl.textContent = node.url;
      urlEl.setAttribute('href', safeHref(node.url));
    }

    var dl = document.getElementById('node-metrics');
    if (dl) {
      clearEl(dl);
      addMetricRow(dl, 'Domain', node.domain);
      addMetricRow(dl, 'Word count', String(node.word_count || 0));
      addMetricRow(dl, 'Cat PageRank', Number(node.pagerank || 0).toFixed(4));
      addMetricRow(dl, 'CC PageRank', node.cc_pagerank != null ? Number(node.cc_pagerank).toFixed(4) : 'n/a');
      addMetricRow(dl, 'Link depth', node.depth != null ? String(node.depth) : 'unreachable');
      addMetricRow(dl, 'Orphan', node.orphan ? 'Yes' : 'No');
      addMetricRow(dl, 'Best SERP rank', node.real_best_rank != null ? '#' + node.real_best_rank : 'unranked');
      addMetricRow(dl, 'Cluster ID', String(node.cluster_id));
      addMetricRow(dl, 'Site focus', Number(node.site_focus || 0).toFixed(3));
      addMetricRow(dl, 'Cannibalization', Number(node.cannibalization_score || 0).toFixed(3));
      addMetricRow(dl, 'Outgoing links', String(node.outgoing_count || 0));
      addMetricRow(dl, 'Edit count', String(node.edit_count || 0));
    }

    renderAnchorList(document.getElementById('incoming-anchors'), node.incoming_anchors, 'source');
    renderAnchorList(document.getElementById('outgoing-anchors'), node.outgoing_anchors, 'target');

    var timeline = document.getElementById('edit-timeline');
    if (timeline) {
      clearEl(timeline);
      var edits = node.edit_history || [];
      if (edits.length === 0) {
        var noneLi = document.createElement('li');
        noneLi.textContent = 'No edit events recorded.';
        timeline.appendChild(noneLi);
      } else {
        edits.forEach(function (ev) {
          var li = document.createElement('li');
          var head = document.createElement('div');
          head.textContent = (ev.timestamp || ev.snapshot_id || 'Snapshot') + ' · ' + (ev.edit_type || 'edit');
          li.appendChild(head);
          if (ev.rank_delta !== null && ev.rank_delta !== undefined) {
            var deltaSpan = document.createElement('span');
            deltaSpan.className = ev.rank_delta >= 0 ? 'cw-delta-pos' : 'cw-delta-neg';
            deltaSpan.textContent = 'Rank delta: ' + (ev.rank_delta >= 0 ? '+' : '') + ev.rank_delta;
            li.appendChild(deltaSpan);
          }
          if (ev.summary) {
            var sumDiv = document.createElement('div');
            sumDiv.className = 'cw-muted';
            sumDiv.textContent = ev.summary;
            li.appendChild(sumDiv);
          }
          timeline.appendChild(li);
        });
      }
    }
  }

  function renderSidebarLists() {
    if (!state.payload) { return; }
    var gapsList = document.getElementById('gaps-list');
    var gapsCount = document.getElementById('gaps-count');
    var gaps = state.payload.gaps || [];
    if (gapsCount) { gapsCount.textContent = String(gaps.length); }
    if (gapsList) {
      clearEl(gapsList);
      if (gaps.length === 0) {
        var emptyGap = document.createElement('li');
        emptyGap.textContent = 'No gap clusters (>=3 domains) yet.';
        gapsList.appendChild(emptyGap);
      } else {
        gaps.forEach(function (gap) {
          var li = document.createElement('li');
          var strong = document.createElement('strong');
          strong.textContent = gap.label + ' ';
          var meta = document.createElement('span');
          meta.className = 'cw-muted';
          meta.textContent = '(' + gap.domain_count + ' domains, ' + gap.page_count + ' pages)';
          li.appendChild(strong);
          li.appendChild(meta);
          gapsList.appendChild(li);
        });
      }
    }

    var domTbody = document.getElementById('domains-tbody');
    var domCount = document.getElementById('domains-count');
    var domains = state.payload.domains || [];
    if (domCount) { domCount.textContent = String(domains.length); }
    if (domTbody) {
      clearEl(domTbody);
      domains.forEach(function (d) {
        var tr = document.createElement('tr');
        var cells = [
          d.domain,
          d.archetype,
          String(d.page_count || 0),
          d.best_rank != null ? '#' + d.best_rank : '-',
          Number(d.avg_site_focus || 0).toFixed(2)
        ];
        cells.forEach(function (txt) {
          var td = document.createElement('td');
          td.textContent = txt;
          tr.appendChild(td);
        });
        tr.addEventListener('click', function () {
          if (searchInput) {
            searchInput.value = d.domain;
            draw();
          }
        });
        domTbody.appendChild(tr);
      });
    }
  }

  function applyPayload(data) {
    state.payload = data;
    state.selectedId = null;
    state.gapClusters = new Set((data.gaps || []).map(function (g) { return g.cluster_id; }));

    if (nicheSelect) {
      clearEl(nicheSelect);
      var niches = data.niches || [];
      if (niches.length === 0) {
        var opt0 = document.createElement('option');
        opt0.value = '';
        opt0.textContent = 'No niches crawled';
        nicheSelect.appendChild(opt0);
      } else {
        niches.forEach(function (n) {
          var opt = document.createElement('option');
          opt.value = n;
          opt.textContent = n;
          if (n === data.niche) { opt.selected = true; }
          nicheSelect.appendChild(opt);
        });
      }
    }

    var statsEl = document.getElementById('web-stats');
    if (statsEl && data.stats) {
      statsEl.textContent = (data.stats.total_nodes || 0) + ' pages · ' +
        (data.stats.total_domains || 0) + ' domains · ' +
        (data.stats.total_edges || 0) + ' edges';
    }

    inspectNode(null);
    renderSidebarLists();
    draw();
  }

  function loadNiche(niche) {
    var url = '/api/web.json' + (niche ? ('?niche=' + encodeURIComponent(niche)) : '');
    fetch(url, { headers: { 'Accept': 'application/json' }, cache: 'no-store' })
      .then(function (resp) { return resp.json(); })
      .then(function (data) { applyPayload(data); })
      .catch(function () {
        var statsEl = document.getElementById('web-stats');
        if (statsEl) { statsEl.textContent = 'Could not load Category Web'; }
      });
  }

  document.addEventListener('DOMContentLoaded', function () {
    resizeCanvas();
    window.addEventListener('resize', resizeCanvas);

    if (nicheSelect) {
      nicheSelect.addEventListener('change', function () {
        loadNiche(nicheSelect.value);
      });
    }
    if (highlightSelect) {
      highlightSelect.addEventListener('change', draw);
    }
    if (searchInput) {
      searchInput.addEventListener('input', draw);
    }
    document.querySelectorAll('.cw-arch-cb, .cw-edge-cb').forEach(function (cb) {
      cb.addEventListener('change', draw);
    });

    var zoomIn = document.getElementById('zoom-in');
    var zoomOut = document.getElementById('zoom-out');
    var zoomReset = document.getElementById('zoom-reset');
    if (zoomIn) { zoomIn.addEventListener('click', function () { state.zoom = Math.min(12, state.zoom * 1.25); draw(); }); }
    if (zoomOut) { zoomOut.addEventListener('click', function () { state.zoom = Math.max(0.3, state.zoom / 1.25); draw(); }); }
    if (zoomReset) {
      zoomReset.addEventListener('click', function () {
        state.zoom = 1.0; state.panX = 0; state.panY = 0;
        if (searchInput) { searchInput.value = ''; }
        draw();
      });
    }

    if (canvas) {
      canvas.addEventListener('wheel', function (ev) {
        ev.preventDefault();
        var rect = canvas.getBoundingClientRect();
        var factor = ev.deltaY < 0 ? 1.15 : 1 / 1.15;
        var nextZoom = Math.min(12, Math.max(0.3, state.zoom * factor));
        var scale = nextZoom / state.zoom;
        var mx = ev.clientX - rect.left - rect.width / 2;
        var my = ev.clientY - rect.top - rect.height / 2;
        state.panX = mx - (mx - state.panX) * scale;
        state.panY = my - (my - state.panY) * scale;
        state.zoom = nextZoom;
        draw();
      }, { passive: false });

      canvas.addEventListener('pointerdown', function (ev) {
        state.isDragging = true;
        state.dragMoved = false;
        state.dragStartX = ev.clientX;
        state.dragStartY = ev.clientY;
        state.panStartX = state.panX;
        state.panStartY = state.panY;
        canvas.classList.add('dragging');
      });

      window.addEventListener('pointermove', function (ev) {
        if (state.isDragging) {
          var dx = ev.clientX - state.dragStartX;
          var dy = ev.clientY - state.dragStartY;
          if (Math.abs(dx) > 4 || Math.abs(dy) > 4) { state.dragMoved = true; }
          state.panX = state.panStartX + dx;
          state.panY = state.panStartY + dy;
          draw();
          return;
        }
        var hit = findNodeAt(ev.clientX, ev.clientY);
        var nextHover = hit ? hit.id : null;
        if (nextHover !== state.hoverId) {
          state.hoverId = nextHover;
          draw();
        }
        if (tooltip) {
          if (hit) {
            var rect = stage.getBoundingClientRect();
            tooltip.hidden = false;
            tooltip.style.left = Math.min(rect.width - 240, Math.max(8, ev.clientX - rect.left + 12)) + 'px';
            tooltip.style.top = Math.min(rect.height - 60, Math.max(8, ev.clientY - rect.top + 12)) + 'px';
            tooltip.textContent = hit.domain + ' · ' + (hit.title || hit.url) +
              (hit.real_best_rank != null ? (' (#' + hit.real_best_rank + ')') : '');
          } else {
            tooltip.hidden = true;
          }
        }
      });

      window.addEventListener('pointerup', function (ev) {
        if (!state.isDragging) { return; }
        state.isDragging = false;
        canvas.classList.remove('dragging');
        if (!state.dragMoved) {
          var hit = findNodeAt(ev.clientX, ev.clientY);
          state.selectedId = hit ? hit.id : null;
          inspectNode(hit);
          draw();
        }
      });
    }

    var params = new URLSearchParams(window.location.search);
    loadNiche(params.get('niche') || '');
  });
})();
"""


def register(app: Any, ui: Any = None, *, store_path: str | Path = DEFAULT_DB_PATH) -> None:
    """Register `/web`, `/api/web.json`, `/static/web.css`, and `/static/web.js` routes on a FastAPI app."""
    from fastapi import Query
    from fastapi.responses import HTMLResponse, JSONResponse, Response

    @app.get("/static/web.css")
    def web_css() -> Response:
        return Response(WEB_CSS, media_type="text/css")

    @app.get("/static/web.js")
    def web_js() -> Response:
        return Response(WEB_JS, media_type="application/javascript")

    @app.get("/web", response_class=HTMLResponse)
    def web_page() -> HTMLResponse:
        return HTMLResponse(render_web_html())

    @app.get("/api/web.json")
    def web_payload_api(
        niche: str | None = Query(default=None),
        max_nodes: int = Query(default=2500, ge=1, le=10000),
    ) -> JSONResponse:
        payload = build_web_payload(store_path=store_path, niche=niche, max_nodes=max_nodes)
        return JSONResponse(payload)


__all__ = [
    "WEB_CSS",
    "WEB_JS",
    "build_web_payload",
    "register",
    "render_web_html",
]
