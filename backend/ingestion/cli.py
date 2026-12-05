"""Command-line entry point for database ingestion."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4

from ingestion.database import APP_ROOT, connect
from ingestion.detail_service import (
    FanqieDetailBatchError,
    import_fanqie_detail_batch_atomic,
    select_fanqie_work_ids,
)
from ingestion.fanqie_detail import fetch_fanqie_word_counts
from ingestion.service import import_fanqie_csv, import_unified_records
from ingestion.service import import_qidian_records, import_qimao_records
from ingestion.service import import_jinjiang_records


ADAPTER_DIR_ENV = "NOVELSCOPE_INGESTION_ADAPTER_DIR"


def resolve_adapter_path(module_filename: str, adapter_dir: Path | None = None) -> Path:
    """Resolve an optional external ingestion adapter without a machine-specific default."""
    configured_dir = adapter_dir or (Path(os.environ[ADAPTER_DIR_ENV]) if os.environ.get(ADAPTER_DIR_ENV) else None)
    if configured_dir is None:
        raise RuntimeError(
            f"External ingestion adapter is not configured. Pass --adapter-dir or set {ADAPTER_DIR_ENV}."
        )
    adapter_path = configured_dir.expanduser().resolve() / module_filename
    if not adapter_path.parent.is_dir():
        raise FileNotFoundError(
            f"Configured external adapter directory does not exist; provide a valid --adapter-dir "
            f"or {ADAPTER_DIR_ENV}."
        )
    if not adapter_path.is_file():
        raise FileNotFoundError(
            f"Required external adapter module '{module_filename}' was not found in the configured directory."
        )
    return adapter_path


def _load_external_adapter(module_filename: str, module_name: str, adapter_dir: Path | None = None):
    adapter_path = resolve_adapter_path(module_filename, adapter_dir)
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location(module_name, adapter_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load configured external adapter module '{module_filename}'.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_fanqie_crawler(adapter_dir: Path | None = None):
    return _load_external_adapter("fanqie.py", "aibook_external_fanqie_adapter", adapter_dir)


def run_qidian_crawl(*, limit: int, batch_key: str, dry_run: bool = False,
                     export_path: Path | None = None, rank_definition_code: str = "sign_new_book_chn21",
                     adapter_dir: Path | None = None) -> dict:
    module = _load_external_adapter("qidian.py", "aibook_external_qidian_adapter", adapter_dir)
    rows = module.crawl_qidian(limit=limit, headless=True)
    if export_path is not None:
        export_path = export_path.resolve()
        export_path.parent.mkdir(parents=True, exist_ok=True)
        if export_path.exists():
            raise FileExistsError(f"Refusing to overwrite existing export: {export_path}")
        module.export_qidian_csv(rows, str(export_path))
    result = import_qidian_records(rows, batch_key=batch_key, dry_run=dry_run,
                                   rank_definition_code=rank_definition_code)
    result.update({"crawler_rows": len(rows), "export_path": str(export_path) if export_path else None})
    return result


def run_qimao_crawl(*, limit: int, batch_key: str, dry_run: bool = False,
                    export_path: Path | None = None, rank_definition_code: str = "boy_hot_month",
                    adapter_dir: Path | None = None) -> dict:
    if not 1 <= limit <= 3:
        raise ValueError("Qimao system ingestion is limited to 1-3 works per run")
    module = _load_external_adapter("qimao.py", "aibook_external_qimao_adapter", adapter_dir)
    rows = module.crawl_qimao(limit=limit)
    if export_path is not None:
        export_path = export_path.resolve()
        export_path.parent.mkdir(parents=True, exist_ok=True)
        module.export_qimao_csv(rows, export_path)
    result = import_qimao_records(rows, batch_key=batch_key, dry_run=dry_run,
                                  rank_definition_code=rank_definition_code)
    result.update({"crawler_rows": len(rows), "export_path": str(export_path) if export_path else None})
    return result


def run_jinjiang_crawl(*, limit: int, batch_key: str, dry_run: bool = False,
                       export_path: Path | None = None,
                       rank_definition_code: str = "monthly_orderstr_5",
                       adapter_dir: Path | None = None) -> dict:
    if not 1 <= limit <= 3:
        raise ValueError("Jinjiang first-run collection is limited to 1-3 works")
    module = _load_external_adapter("jinjiangyue.py", "aibook_external_jinjiang_adapter", adapter_dir)
    rows = module.crawl_jjwxc(limit=limit)
    if export_path is not None:
        export_path = export_path.resolve()
        export_path.parent.mkdir(parents=True, exist_ok=True)
        if export_path.exists():
            raise FileExistsError(f"Refusing to overwrite existing export: {export_path}")
        module.export_excel(rows, export_path)
    result = import_jinjiang_records(rows, batch_key=batch_key, dry_run=dry_run,
                                    rank_definition_code=rank_definition_code)
    result.update({"crawler_rows": len(rows), "export_path": str(export_path) if export_path else None})
    return result


def export_jinjiang_candidate(*, limit: int, export_path: Path, adapter_dir: Path | None = None) -> dict:
    if not 1 <= limit <= 3:
        raise ValueError("Jinjiang update checks are limited to the approved 1-3 work scope")
    module = _load_external_adapter("jinjiangyue.py", "aibook_external_jinjiang_adapter", adapter_dir)
    rows = module.crawl_jjwxc(limit=limit)
    export_path = export_path.resolve()
    export_path.parent.mkdir(parents=True, exist_ok=True)
    if export_path.exists():
        raise FileExistsError(f"Refusing to overwrite existing candidate: {export_path}")
    module.export_json(rows, export_path)
    return {
        "platform": "jjwxc", "rank_definition_code": "monthly_orderstr_5",
        "crawler_rows": len(rows), "source_rank_rows_total": rows[0].get("source_rank_rows_total") if rows else 0,
        "source_period_text": rows[0].get("source_period_text") if rows else None,
        "rank_page_generated_at_raw": rows[0].get("rank_page_generated_at_raw") if rows else None,
        "export_path": str(export_path), "business_snapshots_written": False,
    }


def import_jinjiang_candidate(path: Path, *, batch_key: str,
                              rank_definition_code: str = "monthly_orderstr_5") -> dict:
    rows = json.loads(path.resolve(strict=True).read_text(encoding="utf-8"))
    if not 1 <= len(rows) <= 3:
        raise ValueError("Jinjiang formal candidate must contain 1-3 works")
    result = import_jinjiang_records(rows, batch_key=batch_key, dry_run=False,
                                     rank_definition_code=rank_definition_code)
    result.update({"crawler_rows": len(rows), "source_candidate": str(path.resolve())})
    return result


def _fanqie_target(rank_definition_code: str, *, for_check: bool) -> dict:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT rd.rank_definition_id,rd.definition_code,rd.source_url,rd.source_category,
                          rd.channel,rd.board_type,rd.check_supported,rd.execute_supported
                   FROM rank_definition rd JOIN platform p USING(platform_id)
                   WHERE p.platform_code='fanqie' AND rd.definition_code=%s AND rd.is_active=1""",
                (rank_definition_code,),
            )
            row = cursor.fetchone()
            if not row:
                raise RuntimeError(f"Unknown or inactive Fanqie rank target: {rank_definition_code}")
            if for_check and not row["check_supported"]:
                raise RuntimeError(f"Fanqie target is not enabled for checks: {rank_definition_code}")
            if not for_check and not row["execute_supported"]:
                raise RuntimeError(f"Fanqie target is not enabled for formal ingestion: {rank_definition_code}")
            return row
    finally:
        connection.close()


def export_fanqie_csv(export_path: Path, *, rank_definition_code: str = "rank_1_1_1140",
                      adapter_dir: Path | None = None) -> dict:
    module = _load_fanqie_crawler(adapter_dir)
    target = _fanqie_target(rank_definition_code, for_check=True)
    export_path = export_path.resolve()
    export_path.parent.mkdir(parents=True, exist_ok=True)
    if export_path.exists():
        raise FileExistsError(f"Refusing to overwrite existing export: {export_path}")
    scraped_rows = module.get_fanqie_rank_all_30(
        target_url=target["source_url"],
        # Board taxonomy stays on rank_definition, not as a fabricated work tag.
        fallback_category=None,
    )
    module.save_to_csv(scraped_rows, str(export_path))
    if not export_path.is_file():
        raise RuntimeError("The Fanqie crawler did not produce a CSV export")
    return {
        "export_path": str(export_path),
        "crawler_rows": len(scraped_rows),
        "rank_definition_code": rank_definition_code,
        "source_url": target["source_url"],
        "source_category": target["source_category"],
    }


def run_fanqie_crawler(*, dry_run: bool = False, export_path: Path | None = None,
                       rank_definition_code: str = "rank_1_1_1140", adapter_dir: Path | None = None) -> dict:
    # Keep the CSV export in the project exports directory and never overwrite
    # an existing export. If ingestion fails, the CSV remains
    # available for retry.
    if export_path is None:
        export_dir = APP_ROOT / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        export_path = export_dir / f"fanqie_rank_{stamp}.csv"
    else:
        export_path = export_path.resolve()
        export_path.parent.mkdir(parents=True, exist_ok=True)
    exported = export_fanqie_csv(export_path, rank_definition_code=rank_definition_code, adapter_dir=adapter_dir)
    # A fresh crawler execution is a new observation even when every value is
    # unchanged. The file-import command remains content-hash idempotent.
    result = import_fanqie_csv(
        export_path,
        batch_key=f"crawler:{uuid4().hex}",
        dry_run=dry_run,
        rank_definition_code=rank_definition_code,
    )
    result.update(exported)
    return result


def run_fanqie_direct_crawl(*, limit: int, batch_key: str, rank_definition_code: str,
                            dry_run: bool = False, export_path: Path | None = None,
                            auto_detail_backfill: bool = True, adapter_dir: Path | None = None) -> dict:
    """Crawl Fanqie into structured rows and persist through the unified path."""
    if not 1 <= limit <= 30:
        raise ValueError("Fanqie collection limit must be between 1 and 30")
    module = _load_fanqie_crawler(adapter_dir)
    target = _fanqie_target(rank_definition_code, for_check=False)
    rows = module.get_fanqie_rank_all_30(target_url=target["source_url"], fallback_category=None, limit=limit)
    for row in rows:
        row["rank_definition_code"] = rank_definition_code
        row["platform_code"] = "fanqie"
    if export_path is not None:
        export_path = export_path.resolve()
        export_path.parent.mkdir(parents=True, exist_ok=True)
        if export_path.exists():
            raise FileExistsError(f"Refusing to overwrite existing diagnostic export: {export_path}")
        module.save_to_csv(rows, str(export_path))
    result = import_unified_records("fanqie", rows, batch_key=batch_key, dry_run=dry_run,
                                    rank_definition_code=rank_definition_code)
    result.update({"crawler_rows": len(rows), "export_path": str(export_path) if export_path else None})
    if auto_detail_backfill and not dry_run and result.get("new_source_work_ids"):
        try:
            result["detail_backfill"] = run_fanqie_detail_backfill(
                work_ids=result["new_source_work_ids"], missing_word_count=True,
                limit=len(result["new_source_work_ids"]), dry_run=False,
                batch_key=f"{batch_key}:automatic-detail", record_failure=True,
            )
        except Exception as exc:
            result["detail_backfill"] = {
                "task_type": "detail_backfill", "task_status": "failed",
                "failed_rows": len(result["new_source_work_ids"]), "error": str(exc),
            }
    else:
        result["detail_backfill"] = {
            "task_type": "detail_backfill", "input_rows": 0, "updated_rows": 0,
            "skipped_rows": 0, "failed_rows": 0, "task_status": "complete",
            "reason": "disabled_or_no_new_identities",
        }
    return result


def run_fanqie_detail_backfill(
    *, work_ids: list[str] | None, missing_word_count: bool, limit: int, dry_run: bool,
    batch_key: str | None = None, record_failure: bool = False,
) -> dict:
    selected = select_fanqie_work_ids(
        work_ids=work_ids,
        missing_word_count=missing_word_count,
        limit=limit,
    )
    if not selected:
        return {
            "platform": "fanqie",
            "task_type": "detail_backfill",
            "input_rows": 0,
            "updated_rows": 0,
            "failed_rows": 0,
            "task_status": "complete",
            "quality_status": "unknown",
            "already_imported": False,
            "dry_run": dry_run,
        }
    try:
        results = fetch_fanqie_word_counts(selected)
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"[:3000]
        failure_task = None
        if record_failure and not dry_run:
            failure_task = detail_service.create_fanqie_detail_task(selected)
            detail_service.mark_fanqie_detail_task_failed(
                failure_task["crawl_task_id"], phase="request", error=message,
                request_failed_count=len(selected),
            )
        return {
            "platform": "fanqie", "task_type": "detail_backfill",
            "input_rows": len(selected), "updated_rows": 0, "request_success_rows": 0,
            "request_failed_rows": len(selected), "failed_rows": len(selected),
            "task_status": "failed", "quality_status": "unknown", "dry_run": dry_run,
            "database_writes": 0,
            "error": f"request_failed: {message}", "requested_source_work_ids": selected,
            "crawl_task_id": failure_task["crawl_task_id"] if failure_task else None,
        }
    successful_requests = sum(
        row.get("request_status") in ("success", "field_missing", "parse_failed") for row in results
    )
    failed_requests = len(results) - successful_requests
    try:
        if any(row.get("request_status") != "success" for row in results):
            failed = [row.get("source_work_id") for row in results if row.get("request_status") != "success"]
            raise FanqieDetailBatchError(
                "Atomic detail batch requires every request to succeed; failed work ID(s): "
                + ", ".join(str(value) for value in failed)
            )
        summary = import_fanqie_detail_batch_atomic(results, batch_key=batch_key, dry_run=dry_run)
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"[:3000]
        failure_task = None
        if record_failure and not dry_run:
            failure_task = detail_service.create_fanqie_detail_task(selected)
            detail_service.mark_fanqie_detail_task_failed(
                failure_task["crawl_task_id"], phase="ingest", error=message,
                request_success_count=successful_requests, request_failed_count=failed_requests,
            )
        return {
            "platform": "fanqie", "task_type": "detail_backfill",
            "input_rows": len(selected), "updated_rows": 0,
            "request_success_rows": successful_requests, "request_failed_rows": failed_requests,
            "failed_rows": len(selected), "task_status": "failed", "quality_status": "unknown",
            "dry_run": dry_run, "database_writes": 0,
            "error": f"ingest_failed: {message}",
            "requested_source_work_ids": selected,
            "crawl_task_id": failure_task["crawl_task_id"] if failure_task else None,
        }
    summary["requested_source_work_ids"] = selected
    summary["detail_results"] = [
        {
            "source_work_id": row["source_work_id"],
            "request_status": row["request_status"],
            "http_status": row["http_status"],
            "word_count_raw": row["word_count_raw"],
            "word_count_value": row["word_count_value"],
            "fetched_at_utc": row["fetched_at_utc"],
            "error": row["error"],
        }
        for row in results
    ]
    return summary


def _add_adapter_dir_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--adapter-dir", type=Path,
        help=f"Directory containing optional external platform adapters (or set {ADAPTER_DIR_ENV})",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Import existing aibook crawler output into MySQL")
    subparsers = parser.add_subparsers(dest="command", required=True)

    import_parser = subparsers.add_parser("import-fanqie-csv", help="Import an existing Fanqie CSV export")
    import_parser.add_argument("csv_path", type=Path)
    import_parser.add_argument("--batch-key", help="Use a stable caller-provided key for idempotency")
    import_parser.add_argument("--rank-definition-code", default="rank_1_1_1140")
    import_parser.add_argument("--dry-run", action="store_true", help="Validate and roll back without persisting")

    crawl_parser = subparsers.add_parser("crawl-fanqie", help="Run the existing Fanqie crawler and then import its results")
    crawl_parser.add_argument("--dry-run", action="store_true", help="Run both steps but roll back database changes")
    crawl_parser.add_argument("--export-path", type=Path, help="Optional new CSV output path; existing files are never overwritten")
    crawl_parser.add_argument("--rank-definition-code", default="rank_1_1_1140")
    crawl_parser.add_argument("--machine", action="store_true", help=argparse.SUPPRESS)
    _add_adapter_dir_argument(crawl_parser)

    fanqie_direct_parser = subparsers.add_parser(
        "crawl-fanqie-direct", help="Crawl and ingest Fanqie structured rows without a CSV intermediate",
    )
    fanqie_direct_parser.add_argument("--limit", type=int, default=30)
    fanqie_direct_parser.add_argument("--batch-key", required=True)
    fanqie_direct_parser.add_argument("--rank-definition-code", required=True)
    fanqie_direct_parser.add_argument("--export-path", type=Path, help="Optional diagnostic CSV")
    fanqie_direct_parser.add_argument("--no-detail-backfill", action="store_true")
    fanqie_direct_parser.add_argument("--dry-run", action="store_true")
    fanqie_direct_parser.add_argument("--machine", action="store_true", help=argparse.SUPPRESS)
    _add_adapter_dir_argument(fanqie_direct_parser)

    qidian_parser = subparsers.add_parser("crawl-qidian", help="Crawl the verified Qidian board and ingest directly")
    qidian_parser.add_argument("--limit", type=int, default=3, help="Maximum works to crawl (1-30)")
    qidian_parser.add_argument("--batch-key", required=True, help="Stable key supplied by the task workflow")
    qidian_parser.add_argument("--rank-definition-code", default="sign_new_book_chn21")
    qidian_parser.add_argument("--export-path", type=Path, help="Optional diagnostic CSV; not required for ingestion")
    qidian_parser.add_argument("--dry-run", action="store_true", help="Roll back all business table changes")
    qidian_parser.add_argument("--machine", action="store_true", help=argparse.SUPPRESS)
    _add_adapter_dir_argument(qidian_parser)

    qimao_parser = subparsers.add_parser("crawl-qimao", help="Crawl Qimao male hot monthly board and ingest directly")
    qimao_parser.add_argument("--limit", type=int, default=3, choices=range(1, 4))
    qimao_parser.add_argument("--batch-key", required=True)
    qimao_parser.add_argument("--rank-definition-code", default="boy_hot_month", choices=("boy_hot_month",))
    qimao_parser.add_argument("--export-path", type=Path, help="Optional diagnostic CSV; not required for ingestion")
    qimao_parser.add_argument("--dry-run", action="store_true", help="Roll back all business table changes")
    qimao_parser.add_argument("--machine", action="store_true", help=argparse.SUPPRESS)
    _add_adapter_dir_argument(qimao_parser)

    jinjiang_parser = subparsers.add_parser("crawl-jinjiang", help="Crawl Jinjiang monthly chart and ingest directly")
    jinjiang_parser.add_argument("--limit", type=int, default=3, choices=range(1, 4))
    jinjiang_parser.add_argument("--batch-key", required=True)
    jinjiang_parser.add_argument("--rank-definition-code", default="monthly_orderstr_5", choices=("monthly_orderstr_5",))
    jinjiang_parser.add_argument("--export-path", type=Path, help="Optional diagnostic Excel output")
    jinjiang_parser.add_argument("--dry-run", action="store_true", help="Roll back all database changes")
    jinjiang_parser.add_argument("--machine", action="store_true", help=argparse.SUPPRESS)
    _add_adapter_dir_argument(jinjiang_parser)

    check_jinjiang_parser = subparsers.add_parser("scrape-jinjiang", help="Create a read-only Jinjiang monthly check candidate")
    check_jinjiang_parser.add_argument("--limit", type=int, default=3, choices=range(1, 4))
    check_jinjiang_parser.add_argument("--export-path", type=Path, required=True)
    check_jinjiang_parser.add_argument("--machine", action="store_true", help=argparse.SUPPRESS)
    _add_adapter_dir_argument(check_jinjiang_parser)

    import_jinjiang_parser = subparsers.add_parser("import-jinjiang-candidate", help="Import a previously confirmed Jinjiang candidate")
    import_jinjiang_parser.add_argument("json_path", type=Path)
    import_jinjiang_parser.add_argument("--batch-key", required=True)
    import_jinjiang_parser.add_argument("--rank-definition-code", default="monthly_orderstr_5", choices=("monthly_orderstr_5",))
    import_jinjiang_parser.add_argument("--machine", action="store_true", help=argparse.SUPPRESS)

    scrape_parser = subparsers.add_parser("scrape-fanqie", help="Run the existing Fanqie crawler and export without database writes")
    scrape_parser.add_argument("--export-path", type=Path, required=True)
    scrape_parser.add_argument("--rank-definition-code", default="rank_1_1_1140")
    scrape_parser.add_argument("--machine", action="store_true", help=argparse.SUPPRESS)
    _add_adapter_dir_argument(scrape_parser)
    import_parser.add_argument("--machine", action="store_true", help=argparse.SUPPRESS)

    detail_parser = subparsers.add_parser(
        "backfill-fanqie-details",
        help="Fetch Fanqie detail fields for known works without changing rank snapshots",
    )
    detail_parser.add_argument("--work-id", action="append", dest="work_ids", help="Fanqie source work ID; repeat for multiple IDs")
    detail_parser.add_argument("--missing-word-count", action="store_true", help="Select known works whose latest snapshot has no word count")
    detail_parser.add_argument("--limit", type=int, default=30, help="Maximum works to request (1-500)")
    detail_parser.add_argument("--batch-key", help="Stable detail batch key; omit to use the response fingerprint")
    detail_parser.add_argument("--dry-run", action="store_true", help="Fetch and validate, then roll back database changes")
    detail_parser.add_argument("--machine", action="store_true", help=argparse.SUPPRESS)

    args = parser.parse_args()
    if args.command == "import-fanqie-csv":
        result = import_fanqie_csv(args.csv_path, batch_key=args.batch_key, dry_run=args.dry_run,
                                   rank_definition_code=args.rank_definition_code)
    elif args.command == "crawl-fanqie-direct":
        result = run_fanqie_direct_crawl(
            limit=args.limit, batch_key=args.batch_key,
            rank_definition_code=args.rank_definition_code,
            export_path=args.export_path, dry_run=args.dry_run,
            auto_detail_backfill=not args.no_detail_backfill,
            adapter_dir=args.adapter_dir,
        )
    elif args.command == "crawl-qidian":
        result = run_qidian_crawl(limit=args.limit, batch_key=args.batch_key, dry_run=args.dry_run,
                                  export_path=args.export_path, rank_definition_code=args.rank_definition_code,
                                  adapter_dir=args.adapter_dir)
    elif args.command == "crawl-qimao":
        result = run_qimao_crawl(limit=args.limit, batch_key=args.batch_key, dry_run=args.dry_run,
                                 export_path=args.export_path, rank_definition_code=args.rank_definition_code,
                                 adapter_dir=args.adapter_dir)
    elif args.command == "crawl-jinjiang":
        result = run_jinjiang_crawl(limit=args.limit, batch_key=args.batch_key, dry_run=args.dry_run,
                                    export_path=args.export_path, rank_definition_code=args.rank_definition_code,
                                    adapter_dir=args.adapter_dir)
    elif args.command == "scrape-jinjiang":
        result = export_jinjiang_candidate(limit=args.limit, export_path=args.export_path,
                                           adapter_dir=args.adapter_dir)
    elif args.command == "import-jinjiang-candidate":
        result = import_jinjiang_candidate(args.json_path, batch_key=args.batch_key,
                                           rank_definition_code=args.rank_definition_code)
    elif args.command == "backfill-fanqie-details":
        result = run_fanqie_detail_backfill(
            work_ids=args.work_ids,
            missing_word_count=args.missing_word_count,
            limit=args.limit,
            dry_run=args.dry_run,
            batch_key=args.batch_key,
        )
    elif args.command == "scrape-fanqie":
        result = export_fanqie_csv(args.export_path, rank_definition_code=args.rank_definition_code,
                                   adapter_dir=args.adapter_dir)
    else:
        result = run_fanqie_crawler(dry_run=args.dry_run, export_path=args.export_path,
                                    rank_definition_code=args.rank_definition_code,
                                    adapter_dir=args.adapter_dir)
    if getattr(args, "machine", False):
        print("AIBOOK_RESULT=" + json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("failed_rows", 0) == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
