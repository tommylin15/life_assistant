#!/usr/bin/env python3
"""Write local systemd daily batch results & AI prompt snapshot to the Admin Center DB."""
from __future__ import annotations

import argparse
import asyncio
import ctypes
from datetime import date, datetime, timezone
import json
from pathlib import Path
import sys
import uuid
from zoneinfo import ZoneInfo

try:
    ctypes.cdll.LoadLibrary("/mnt/stateful_partition/antigravity/.local/lib/libstdc++.so.6")
except OSError:
    pass

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select  # noqa: E402

from app.db.session import SessionLocal  # noqa: E402
from app.models.batch_report import BatchRunReport  # noqa: E402
from app.models.execution_log import ExecutionLog  # noqa: E402
from app.services.batch_prompts import get_active_prompt  # noqa: E402

TPE_TZ = ZoneInfo("Asia/Taipei")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Upsert local daily batch execution report into batch_run_reports."
    )
    parser.add_argument(
        "--batch-type",
        required=True,
        choices=["tw_events", "food_discounts"],
    )
    parser.add_argument(
        "--run-date",
        default=datetime.now(TPE_TZ).date().isoformat(),
        help="YYYY-MM-DD (Asia/Taipei)",
    )
    parser.add_argument("--batch-id", required=True)
    parser.add_argument("--status", required=True, choices=["PASS", "PARTIAL", "FAIL"])
    parser.add_argument("--trigger-source", default="local_systemd")
    parser.add_argument("--new-count", type=int, default=0)
    parser.add_argument("--updated-count", type=int, default=0)
    parser.add_argument("--expired-count", type=int, default=0)
    parser.add_argument("--unchanged-count", type=int, default=0)
    parser.add_argument("--blocked-count", type=int, default=None)
    parser.add_argument("--blocked-sources-json", default="[]")
    parser.add_argument("--suggested-changes-json", default="[]")
    parser.add_argument("--ai-model", default="Gemini 4 Hydrogen (Low)")
    parser.add_argument("--ai-prompt-version", default="local-systemd-v1")
    parser.add_argument("--ai-prompt-full", default=None)
    parser.add_argument("--ai-prompt-file", default=None)
    parser.add_argument("--summary", required=True)
    parser.add_argument("--details-json", default="{}")
    return parser.parse_args()


async def _upsert_report(args: argparse.Namespace) -> dict:
    run_date = date.fromisoformat(args.run_date)
    now = datetime.now(timezone.utc)
    blocked_sources = json.loads(args.blocked_sources_json)
    suggested_changes = json.loads(args.suggested_changes_json)
    details = json.loads(args.details_json)

    prompt_text = args.ai_prompt_full
    if not prompt_text and args.ai_prompt_file:
        prompt_text = Path(args.ai_prompt_file).read_text(encoding="utf-8")

    async with SessionLocal() as db:
        if not prompt_text:
            active_prompt = await get_active_prompt(db, args.batch_type)
            prompt_text = active_prompt.system_prompt

        report = await db.scalar(
            select(BatchRunReport).where(BatchRunReport.batch_id == args.batch_id)
        )
        if report is None:
            report = BatchRunReport(
                id=str(uuid.uuid4()),
                batch_id=args.batch_id,
                started_at=now,
            )
            db.add(report)

        report.batch_type = args.batch_type
        report.run_date = run_date
        report.status = args.status
        report.trigger_source = args.trigger_source
        report.finished_at = now
        report.new_items_count = args.new_count
        report.updated_items_count = args.updated_count
        report.expired_items_count = args.expired_count
        report.unchanged_items_count = args.unchanged_count
        report.blocked_sources = blocked_sources
        report.blocked_count = (
            args.blocked_count if args.blocked_count is not None else len(blocked_sources)
        )
        report.ai_prompt_version = args.ai_prompt_version
        report.ai_prompt_full = prompt_text
        report.ai_model_used = args.ai_model
        report.has_prompt_suggestion = bool(suggested_changes)
        report.suggested_prompt_changes = suggested_changes
        report.summary = args.summary
        report.details = details

        db.add(
            ExecutionLog(
                id=str(uuid.uuid4()),
                request_id=args.batch_id,
                user_sub=f"job:{args.trigger_source}",
                action_type=f"batch.{args.batch_type}",
                provider=args.trigger_source,
                status="success" if args.status == "PASS" else "partial",
                result=args.status.lower(),
                entity_type="batch_run_reports",
                entity_id=report.id,
                summary=args.summary[:500],
                finished_at=now,
            )
        )
        await db.commit()
        return {
            "id": report.id,
            "batch_id": report.batch_id,
            "batch_type": report.batch_type,
            "run_date": report.run_date.isoformat(),
            "status": report.status,
            "ai_model_used": report.ai_model_used,
        }


def main() -> None:
    args = _parse_args()
    result = asyncio.run(_upsert_report(args))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
