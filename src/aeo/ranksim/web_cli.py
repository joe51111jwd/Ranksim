"""CLI entrypoint for Category Web, HTML cleaning, R2 sharding, and Edit-Outcome mining.

Usage:
    python -m aeo.ranksim web --help
    python -m aeo.ranksim web stats
    python -m aeo.ranksim web clean-html --input <file-or-dir> --niche plumbing
    python -m aeo.ranksim web crawl --niche plumbing --panel-dir data/forecast/cache/panel_labs
    python -m aeo.ranksim web sync-r2 --dry-run
    python -m aeo.ranksim web mine-edits --panel-dir data/forecast/cache/panel_labs --dry-run
    python -m aeo.ranksim web sync-sweep --date 2026-12-05
    python -m aeo.ranksim web eval-edits --out docs/EDIT_OUTCOME_FINDINGS.md
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from aeo.ranksim.hygiene import clean_and_classify_html, is_excluded_site
from aeo.ranksim.r2_archive import R2Archive, R2Config
from aeo.ranksim.web_store import WebStore

DEFAULT_DB_PATH = Path("data/category_web.db")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iter_raw_html_records(input_path: Path):
    """Yield raw HTML dicts {url, html, http_status, captured_at, html_source} from Parquet, JSONL, or HTML dir."""
    if input_path.is_dir():
        for child in sorted(input_path.rglob("*")):
            if not child.is_file():
                continue
            if child.suffix.lower() in {".parquet", ".jsonl", ".ndjson"}:
                yield from _iter_raw_html_records(child)
        return

    suffix = input_path.suffix.lower()
    if suffix == ".parquet":
        import pyarrow.parquet as pq

        table = pq.read_table(input_path)
        for row in table.to_pylist():
            url = str(row.get("url") or row.get("canonical_url") or "").strip()
            html = str(row.get("raw_html") or row.get("html") or "")
            if not url:
                continue
            yield {
                "url": url,
                "html": html,
                "http_status": int(row.get("http_status") or 200),
                "captured_at": str(row.get("captured_at") or _utc_now()),
                "html_source": str(row.get("html_source") or "live_crawl"),
                "html_age_days": float(row.get("html_age_days") or 0.0),
            }
        return

    if suffix in {".jsonl", ".ndjson"}:
        with input_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                text = line.strip()
                if not text:
                    continue
                row = json.loads(text)
                url = str(row.get("url") or row.get("canonical_url") or "").strip()
                html = str(row.get("raw_html") or row.get("html") or "")
                if not url:
                    continue
                yield {
                    "url": url,
                    "html": html,
                    "http_status": int(row.get("http_status") or 200),
                    "captured_at": str(row.get("captured_at") or _utc_now()),
                    "html_source": str(row.get("html_source") or "live_crawl"),
                    "html_age_days": float(row.get("html_age_days") or 0.0),
                }
        return

    raise ValueError(f"Unsupported input format for clean-html: {input_path} (expected .parquet, .jsonl, or directory)")


def _cmd_stats(args: argparse.Namespace) -> int:
    store = WebStore(args.db)
    try:
        summary = store.stats(niche=args.niche)
    finally:
        store.close()
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        print(f"Category Web DB: {args.db}")
        for key, value in sorted(summary.items()):
            print(f"  {key}: {value}")
    return 0


def _cmd_clean_html(args: argparse.Namespace) -> int:
    input_path = Path(args.input)
    if not input_path.exists():
        print(f"Input path does not exist: {input_path}", file=sys.stderr)
        return 2
    snapshot_id = args.snapshot_id or f"{datetime.now(timezone.utc).strftime('%Y-%m-%d')}-clean"
    counts: dict[str, int] = {"processed": 0, "clean": 0, "excluded_skipped": 0, "quarantined": 0}
    quarantine_breakdown: dict[str, int] = {}

    store = None if args.dry_run else WebStore(args.db)
    try:
        for rec in _iter_raw_html_records(input_path):
            if is_excluded_site(rec["url"]):
                counts["excluded_skipped"] += 1
                continue
            counts["processed"] += 1
            result = clean_and_classify_html(rec["url"], rec["html"], http_status=rec["http_status"])
            if result.is_clean:
                counts["clean"] += 1
            else:
                counts["quarantined"] += 1
                quarantine_breakdown[result.quarantine_status] = quarantine_breakdown.get(result.quarantine_status, 0) + 1
            if store is not None:
                store.insert_page_version(
                    result,
                    niche=args.niche,
                    snapshot_id=snapshot_id,
                    captured_at=rec["captured_at"],
                    html_source=rec["html_source"],
                    html_age_days=rec["html_age_days"],
                    raw_html=rec["html"] if result.is_clean else None,
                )
        r2_summary = None
        if store is not None and args.sync_r2:
            r2 = R2Archive(R2Config())
            r2_summary = r2.sync_store_versions_to_r2(store, niche=args.niche, dry_run=args.dry_run)
    finally:
        if store is not None:
            store.close()

    payload = {
        "dry_run": args.dry_run,
        "niche": args.niche,
        "snapshot_id": snapshot_id,
        "counts": counts,
        "quarantine_breakdown": quarantine_breakdown,
        "r2_sync": r2_summary,
    }
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(
            f"Cleaned {counts['processed']} pages ({counts['clean']} clean, "
            f"{counts['quarantined']} quarantined, {counts['excluded_skipped']} excluded)."
        )
        if quarantine_breakdown:
            print("Quarantine breakdown:", json.dumps(quarantine_breakdown, sort_keys=True))
        if r2_summary is not None:
            print("R2 sync:", json.dumps(r2_summary, sort_keys=True))
    return 0


def _cmd_crawl(args: argparse.Namespace) -> int:
    from aeo.ranksim.category_web import build_semantic_edges, crawl_category_web, discover_domains_from_panel

    panel_dir = Path(args.panel_dir)
    if not panel_dir.exists():
        print(f"Panel path not found: {panel_dir}", file=sys.stderr)
        return 2
    seeds = discover_domains_from_panel(panel_dir, niche=args.niche, max_domains=args.max_domains)
    if args.dry_run:
        summary = {
            "dry_run": True,
            "niche": args.niche,
            "panel_dir": str(panel_dir),
            "domains_discovered": len(seeds),
            "sample_domains": [item["domain"] for item in seeds[:15]],
        }
        print(json.dumps(summary, indent=2))
        return 0
    if not seeds:
        print(f"No eligible domains discovered in {panel_dir} for niche={args.niche!r}.", file=sys.stderr)
        return 1

    snapshot_id = args.snapshot_id or f"{datetime.now(timezone.utc).strftime('%Y-%m-%d')}-{args.niche}-web"
    store = WebStore(args.db)
    try:
        crawl_summary = asyncio.run(
            crawl_category_web(
                seeds=seeds,
                store=store,
                niche=args.niche,
                snapshot_id=snapshot_id,
                vendor_cap=args.vendor_cap,
                directory_cap=args.directory_cap,
                max_depth=args.max_depth,
                per_host_delay=args.delay,
            )
        )
        sem_edges = 0
        if args.build_semantic:
            sem_edges = build_semantic_edges(store, niche=args.niche, snapshot_id=snapshot_id)
        r2_summary = None
        if args.sync_r2:
            r2 = R2Archive(R2Config())
            r2_summary = r2.sync_store_versions_to_r2(store, niche=args.niche, dry_run=False)
    finally:
        store.close()

    print(
        json.dumps(
            {
                "niche": args.niche,
                "snapshot_id": snapshot_id,
                "crawl": crawl_summary,
                "semantic_edges": sem_edges,
                "r2_sync": r2_summary,
            },
            indent=2,
            default=str,
        )
    )
    return 0


def _cmd_sync_r2(args: argparse.Namespace) -> int:
    store = WebStore(args.db)
    try:
        r2 = R2Archive(R2Config())
        summary = r2.sync_store_versions_to_r2(
            store,
            niche=args.niche,
            batch_size=args.batch_size,
            dry_run=args.dry_run,
        )
    finally:
        store.close()
    print(json.dumps(summary, indent=2, sort_keys=True, default=str))
    return 0


def _cmd_mine_edits(args: argparse.Namespace) -> int:
    from aeo.ranksim.archive_diff import fetch_archive_pairs_batch
    from aeo.ranksim.edit_features import classify_edit_with_llm, extract_edit_diff_features
    from aeo.ranksim.edit_miner import detect_movers_and_controls, load_serp_history_from_panel

    panel_dir = Path(args.panel_dir)
    if not panel_dir.exists():
        print(f"Panel path not found: {panel_dir}", file=sys.stderr)
        return 2
    rows = load_serp_history_from_panel(panel_dir)
    if args.niche:
        rows = [row for row in rows if str(row.get("niche") or "").lower() == args.niche.lower()]
    candidates = detect_movers_and_controls(rows)
    if args.max_candidates > 0:
        candidates = candidates[: args.max_candidates]

    if args.dry_run:
        movers = sum(1 for c in candidates if not c.is_control)
        controls = sum(1 for c in candidates if c.is_control)
        clean_window = sum(1 for c in candidates if not c.in_core_update_window)
        print(
            json.dumps(
                {
                    "dry_run": True,
                    "rows_loaded": len(rows),
                    "candidates_selected": len(candidates),
                    "movers": movers,
                    "controls": controls,
                    "outside_core_updates": clean_window,
                    "use_llm": args.use_llm,
                    "max_usd": args.max_usd,
                },
                indent=2,
            )
        )
        return 0

    pairs = fetch_archive_pairs_batch([(c.url, c.t1_date, c.t2_date) for c in candidates])
    store = WebStore(args.db)
    stored = 0
    try:
        for cand, pair in zip(candidates, pairs):
            if pair is None:
                continue
            before_id = store.insert_page_version(
                pair.before_clean,
                niche=cand.niche or (args.niche or "general"),
                snapshot_id=f"hist-{cand.t1_date}",
                captured_at=pair.before.captured_date + "T00:00:00Z",
                html_source=pair.before.source,
                html_age_days=0.0,
                raw_html=pair.before_html,
            )
            after_id = store.insert_page_version(
                pair.after_clean,
                niche=cand.niche or (args.niche or "general"),
                snapshot_id=f"hist-{cand.t2_date}",
                captured_at=pair.after.captured_date + "T00:00:00Z",
                html_source=pair.after.source,
                html_age_days=0.0,
                raw_html=pair.after_html,
            )
            diff_feats = extract_edit_diff_features(pair.before_clean, pair.after_clean, cand.search)
            edit_category = "no_edit" if pair.no_edit else "unclassified"
            summary_text = ""
            if args.use_llm and not pair.no_edit:
                llm_out = classify_edit_with_llm(
                    pair.before_clean,
                    pair.after_clean,
                    cand.search,
                    max_usd=args.max_usd,
                )
                if llm_out:
                    edit_category = str(llm_out.get("edit_category") or edit_category)
                    summary_text = str(llm_out.get("summary") or "")
                    for k in ("intent_alignment_delta", "specificity_depth_delta", "before_relevance", "after_relevance"):
                        if k in llm_out:
                            diff_feats[k] = llm_out[k]
            store.insert_edit_event(
                {
                    "url": cand.url,
                    "domain": cand.domain,
                    "search": cand.search,
                    "niche": cand.niche or (args.niche or "general"),
                    "source": "historical_cc" if pair.after.source == "common_crawl" else "historical_wayback",
                    "before_version_id": before_id,
                    "after_version_id": after_id,
                    "t1_date": cand.t1_date,
                    "edit_detected_date": pair.after.captured_date,
                    "t2_date": cand.t2_date,
                    "rank_before": cand.rank_before,
                    "rank_after": cand.rank_after,
                    "rank_delta": cand.rank_delta,
                    "domain_median_delta": cand.domain_median_delta,
                    "in_core_update_window": cand.in_core_update_window,
                    "is_control": cand.is_control,
                    "diff_features_json": diff_feats,
                    "edit_category": edit_category,
                    "summary": summary_text,
                }
            )
            stored += 1
    finally:
        store.close()
    print(json.dumps({"candidates": len(candidates), "edit_events_stored": stored}, indent=2))
    return 0


def _load_scoreboard_readings(scoreboard_db: Path, date_str: str, default_niche: str) -> list[dict[str, Any]]:
    if not scoreboard_db.is_file():
        return []
    conn = sqlite3.connect(str(scoreboard_db))
    conn.row_factory = sqlite3.Row
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if {"readings", "reading_positions"}.issubset(tables):
            rows = conn.execute(
                """
                SELECT r.search, r.taken_at AS observed_date, rp.site AS domain, rp.best_url AS url, rp.position
                FROM readings r
                JOIN reading_positions rp ON rp.reading_id = r.reading_id
                WHERE substr(r.taken_at, 1, 10) = ?
                  AND rp.position <= 20
                  AND COALESCE(r.degraded, 0) = 0
                  AND UPPER(COALESCE(r.label, 'REAL')) = 'REAL'
                """,
                (date_str[:10],),
            ).fetchall()
            return [
                {
                    "search": row["search"],
                    "niche": default_niche,
                    "observed_date": str(row["observed_date"])[:10],
                    "url": row["url"],
                    "domain": row["domain"],
                    "position": float(row["position"]),
                }
                for row in rows
                if row["url"]
            ]
    finally:
        conn.close()
    return []


def _cmd_sync_sweep(args: argparse.Namespace) -> int:
    from aeo.ranksim.live_web_sweep import sync_live_sweep

    readings = _load_scoreboard_readings(Path(args.scoreboard), args.date, args.niche)
    if args.dry_run:
        print(
            json.dumps(
                {
                    "dry_run": True,
                    "date": args.date,
                    "scoreboard": args.scoreboard,
                    "readings_found": len(readings),
                },
                indent=2,
            )
        )
        return 0
    store = WebStore(args.db)
    try:
        r2 = R2Archive(R2Config()) if args.sync_r2 else None
        summary = sync_live_sweep(args.date, store=store, readings=readings, r2=r2, dry_run_r2=False)
    finally:
        store.close()
    print(json.dumps(summary, indent=2, default=str))
    return 0


def _cmd_eval_edits(args: argparse.Namespace) -> int:
    from aeo.ranksim.edit_eval import (
        load_edit_events_from_store,
        render_edit_findings_markdown,
        train_and_eval_edit_delta,
    )

    events = load_edit_events_from_store(args.db, niche=args.niche)
    report = train_and_eval_edit_delta(events)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(render_edit_findings_markdown(report), encoding="utf-8")
    printable = {k: v for k, v in report.items() if k != "model_bundle"}
    if args.json:
        print(json.dumps(printable, indent=2, default=str))
    else:
        print(render_edit_findings_markdown(report))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ranksim web",
        description="Category Web crawler, HTML hygiene cleaner, Cloudflare R2 sharding, and Edit-Outcome miner.",
    )
    sub = parser.add_subparsers(dest="web_command", required=True)

    stats = sub.add_parser("stats", help="Show Category Web & Edit-Event database counts.")
    stats.add_argument("--db", default=str(DEFAULT_DB_PATH))
    stats.add_argument("--niche", default=None)
    stats.add_argument("--json", action="store_true")

    clean = sub.add_parser("clean-html", help="Run hygiene/quarantine cleaner over raw Parquet/JSONL HTML dumps.")
    clean.add_argument("--input", required=True, help="Parquet file, JSONL file, or directory of raw HTML records.")
    clean.add_argument("--niche", required=True, help="Niche label (e.g. plumbing, roofing, hvac).")
    clean.add_argument("--snapshot-id", default=None)
    clean.add_argument("--db", default=str(DEFAULT_DB_PATH))
    clean.add_argument("--sync-r2", action="store_true", help="Pack cleaned raw HTML into zstd Parquet shards for R2.")
    clean.add_argument("--dry-run", action="store_true")
    clean.add_argument("--json", action="store_true")

    crawl = sub.add_parser("crawl", help="Crawl full Category Web sitemaps & links for real SERP-discovered domains.")
    crawl.add_argument("--niche", required=True)
    crawl.add_argument("--panel-dir", default="data/forecast/cache/panel_labs")
    crawl.add_argument("--snapshot-id", default=None)
    crawl.add_argument("--db", default=str(DEFAULT_DB_PATH))
    crawl.add_argument("--vendor-cap", type=int, default=300)
    crawl.add_argument("--directory-cap", type=int, default=50)
    crawl.add_argument("--max-domains", type=int, default=200)
    crawl.add_argument("--max-depth", type=int, default=3)
    crawl.add_argument("--delay", type=float, default=1.0)
    crawl.add_argument("--build-semantic", action="store_true")
    crawl.add_argument("--sync-r2", action="store_true")
    crawl.add_argument("--dry-run", action="store_true")

    sync_r2 = sub.add_parser("sync-r2", help="Pack inline HTML into 50-100 MB zstd Parquet shards and upload to Cloudflare R2.")
    sync_r2.add_argument("--db", default=str(DEFAULT_DB_PATH))
    sync_r2.add_argument("--niche", default=None)
    sync_r2.add_argument("--batch-size", type=int, default=1000)
    sync_r2.add_argument("--dry-run", action="store_true")

    mine = sub.add_parser("mine-edits", help="Mine historical edit-outcome pairs from past SERP panels (Common Crawl first, Wayback fallback).")
    mine.add_argument("--panel-dir", default="data/forecast/cache/panel_labs")
    mine.add_argument("--db", default=str(DEFAULT_DB_PATH))
    mine.add_argument("--niche", default=None)
    mine.add_argument("--max-candidates", type=int, default=2000)
    mine.add_argument("--use-llm", action="store_true", help="Classify non-cosmetic edits with OpenRouter DeepSeek V4.1 Flash.")
    mine.add_argument("--max-usd", type=float, default=20.0)
    mine.add_argument("--dry-run", action="store_true")

    sweep = sub.add_parser("sync-sweep", help="Fetch same-day HTML for assembled live readings and detect live edits.")
    sweep.add_argument("--date", required=True, help="UTC date YYYY-MM-DD of assembled readings.")
    sweep.add_argument("--scoreboard", default="data/forecast/scoreboard.db")
    sweep.add_argument("--db", default=str(DEFAULT_DB_PATH))
    sweep.add_argument("--niche", default="general")
    sweep.add_argument("--sync-r2", action="store_true")
    sweep.add_argument("--dry-run", action="store_true")

    eval_cmd = sub.add_parser("eval-edits", help="Evaluate historical & live edit outcomes with strict temporal split.")
    eval_cmd.add_argument("--db", default=str(DEFAULT_DB_PATH))
    eval_cmd.add_argument("--niche", default=None)
    eval_cmd.add_argument("--out", default=None, help="Optional Markdown report path (e.g. docs/EDIT_OUTCOME_FINDINGS.md).")
    eval_cmd.add_argument("--json", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {
        "stats": _cmd_stats,
        "clean-html": _cmd_clean_html,
        "crawl": _cmd_crawl,
        "sync-r2": _cmd_sync_r2,
        "mine-edits": _cmd_mine_edits,
        "sync-sweep": _cmd_sync_sweep,
        "eval-edits": _cmd_eval_edits,
    }
    return handlers[args.web_command](args)
