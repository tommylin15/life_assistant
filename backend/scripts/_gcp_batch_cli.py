"""GCP Cloud Run Job 共用 CLI 執行器（美食優惠與台灣活動批次）。"""
import argparse
import asyncio
from datetime import date
import json
import logging
from pathlib import Path
import sys
from typing import Awaitable, Callable

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db.session import SessionLocal, engine  # noqa: E402
from app.models.batch_report import BatchRunReport  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)


def parse_batch_cli_args(description: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--date", help="指定台北時間日期（YYYY-MM-DD），預設為今日")
    parser.add_argument(
        "--force-discovery",
        action="store_true",
        help="即使非輪替日也強制執行 AI 探索",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="僅模擬演算與輸出結果，不寫入資料庫",
    )
    parser.add_argument(
        "--trigger-source",
        default="cloud_scheduler",
        help="觸發來源標記（例如 cloud_scheduler / manual）",
    )
    return parser.parse_args()


async def _execute_runner(
    runner: Callable[..., Awaitable[BatchRunReport]],
    args: argparse.Namespace,
) -> int:
    target_date = date.fromisoformat(args.date) if args.date else None
    try:
        async with SessionLocal() as db:
            report = await runner(
                db,
                run_date=target_date,
                force_discovery=args.force_discovery,
                dry_run=args.dry_run,
                trigger_source=args.trigger_source,
            )
            output = {
                "batch_id": report.batch_id,
                "batch_type": report.batch_type,
                "run_date": report.run_date.isoformat(),
                "status": report.status,
                "new_items_count": report.new_items_count,
                "updated_items_count": report.updated_items_count,
                "expired_items_count": report.expired_items_count,
                "blocked_count": report.blocked_count,
                "has_prompt_suggestion": report.has_prompt_suggestion,
                "summary": report.summary,
            }
            print(json.dumps(output, ensure_ascii=False))
            return 1 if report.status == "FAIL" else 0
    finally:
        await engine.dispose()


def run_batch_entrypoint(
    description: str,
    runner: Callable[..., Awaitable[BatchRunReport]],
) -> int:
    args = parse_batch_cli_args(description)
    return asyncio.run(_execute_runner(runner, args))


async def _execute_combined_runners(
    runners: list[tuple[str, Callable[..., Awaitable[BatchRunReport]]]],
    args: argparse.Namespace,
) -> int:
    target_date = date.fromisoformat(args.date) if args.date else None
    results: list[dict] = []
    has_failure = False
    try:
        for label, runner in runners:
            try:
                async with SessionLocal() as db:
                    report = await runner(
                        db,
                        run_date=target_date,
                        force_discovery=args.force_discovery,
                        dry_run=args.dry_run,
                        trigger_source=args.trigger_source,
                    )
                    results.append(
                        {
                            "label": label,
                            "batch_id": report.batch_id,
                            "batch_type": report.batch_type,
                            "run_date": report.run_date.isoformat(),
                            "status": report.status,
                            "new_items_count": report.new_items_count,
                            "updated_items_count": report.updated_items_count,
                            "expired_items_count": report.expired_items_count,
                            "blocked_count": report.blocked_count,
                            "has_prompt_suggestion": report.has_prompt_suggestion,
                            "summary": report.summary,
                        }
                    )
                    if report.status == "FAIL":
                        has_failure = True
            except Exception as exc:
                # 單一子批次發生未預期例外時記錄錯誤，確保後續子批次仍繼續執行
                logging.exception("Combined batch sub-task '%s' failed", label)
                has_failure = True
                results.append(
                    {
                        "label": label,
                        "status": "FAIL",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
        print(json.dumps({"results": results}, ensure_ascii=False))
        return 1 if has_failure else 0
    finally:
        await engine.dispose()


def run_combined_batch_entrypoint(
    description: str,
    runners: list[tuple[str, Callable[..., Awaitable[BatchRunReport]]]],
) -> int:
    args = parse_batch_cli_args(description)
    return asyncio.run(_execute_combined_runners(runners, args))
