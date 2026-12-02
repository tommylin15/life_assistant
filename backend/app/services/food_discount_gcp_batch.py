"""雙北 41 區美食優惠 GCP DB-First 每日批次服務（淘汰 Excel 與 rclone）。"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
import logging
from typing import Any, Optional
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.batch_report import BatchRunReport
from app.models.execution_log import ExecutionLog
from app.models.food_discount import FoodDiscount
from app.services.batch_ai_client import generate_prompt_suggestions, run_grounded_json_discovery
from app.services.batch_prompts import get_active_prompt
from app.services.food_discount_handoff import BUSINESS_FIELDS, FoodHandoffItem, canonical_food_hash
from app.services.tw_request_router import TWRequestRouter

logger = logging.getLogger(__name__)
TAIPEI = timezone(timedelta(hours=8))

# 週一／三／五雙北 41 區輪替探索表（0=週一, 2=週三, 4=週五）
ROTATION_DISTRICTS: dict[int, list[str]] = {
    0: [
        "台北市中正區", "台北市中山區", "台北市松山區", "台北市大安區", "台北市信義區",
        "新北市板橋區", "新北市中和區", "新北市永和區", "新北市新莊區", "新北市三重區",
        "新北市新店區", "新北市汐止區", "新北市林口區", "新北市蘆洲區",
    ],
    2: [
        "台北市大同區", "台北市萬華區", "台北市文山區", "台北市南港區",
        "新北市土城區", "新北市樹林區", "新北市鶯歌區", "新北市三峽區", "新北市淡水區",
        "新北市五股區", "新北市泰山區", "新北市瑞芳區", "新北市深坑區", "新北市八里區",
    ],
    4: [
        "台北市內湖區", "台北市士林區", "台北市北投區",
        "新北市石碇區", "新北市坪林區", "新北市三芝區", "新北市石門區", "新北市平溪區",
        "新北市雙溪區", "新北市貢寮區", "新北市金山區", "新北市萬里區", "新北市烏來區",
    ],
}


def _row_to_business_dict(row: FoodDiscount) -> dict[str, Any]:
    return {field: getattr(row, field, None) for field in BUSINESS_FIELDS}


def _to_decimal_or_none(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return Decimal(str(value))


async def _run_db_expiry_maintenance(
    db: AsyncSession, *, run_date: date, dry_run: bool = False
) -> dict[str, int]:
    """直接在 PostgreSQL 執行每日效期轉態與滿 30 日封存。"""
    rows = (await db.scalars(select(FoodDiscount))).all()
    expired_count = 0
    claim_closed_count = 0
    archived_stale_count = 0
    unchanged_count = 0
    now_utc = datetime.now(timezone.utc)

    for row in rows:
        new_visibility = row.visibility_status
        if (
            row.offer_ends_on is not None
            and row.offer_ends_on < run_date
            and row.visibility_status not in ("EXPIRED", "ARCHIVED_EXPIRED")
        ):
            new_visibility = "EXPIRED"
            expired_count += 1
        elif (
            row.claim_deadline_on is not None
            and row.claim_deadline_on < run_date
            and row.visibility_status == "VISIBLE_SOURCE_ONLY"
        ):
            new_visibility = "CLAIM_CLOSED"
            claim_closed_count += 1
        elif (
            row.offer_ends_on is None
            and row.claim_status == "COLLECTED_SOURCE_CLAIM"
            and row.last_positive_on is not None
            and (run_date - row.last_positive_on).days >= 30
            and row.visibility_status not in ("ARCHIVED_STALE", "EXPIRED", "ARCHIVED_EXPIRED")
        ):
            new_visibility = "ARCHIVED_STALE"
            archived_stale_count += 1

        if new_visibility != row.visibility_status:
            if not dry_run:
                row.visibility_status = new_visibility
                row.content_hash = canonical_food_hash(_row_to_business_dict(row))
                row.updated_at = now_utc
        else:
            unchanged_count += 1

    return {
        "total_checked": len(rows),
        "expired_count": expired_count,
        "claim_closed_count": claim_closed_count,
        "archived_stale_count": archived_stale_count,
        "updated_maintenance_count": claim_closed_count + archived_stale_count,
        "unchanged_count": unchanged_count,
    }


async def run_food_discount_gcp_batch(
    db: AsyncSession,
    *,
    run_date: Optional[date] = None,
    force_discovery: bool = False,
    dry_run: bool = False,
    trigger_source: str = "cloud_scheduler",
    router: Optional[TWRequestRouter] = None,
    discovery_runner=run_grounded_json_discovery,
    verify_source_urls: bool = True,
) -> BatchRunReport:
    """執行美食優惠 GCP DB-First 每日批次，並產出 BatchRunReport。"""
    started_at = datetime.now(timezone.utc)
    target_date = run_date or datetime.now(TAIPEI).date()
    batch_id = f"FOOD-GCP-{target_date.strftime('%Y%m%d')}"
    req_router = router or TWRequestRouter()

    active_prompt = await get_active_prompt(db, "food_discounts")
    # 讀完設定後先結束只讀交易，待網路驗證與 AI 探索完成後再集中執行 DB 寫入，避免長連線超時
    await db.rollback()

    scheduled_districts = ROTATION_DISTRICTS.get(target_date.weekday(), [])
    discovery_ran = force_discovery or bool(scheduled_districts)
    target_districts = scheduled_districts or (ROTATION_DISTRICTS[0] if force_discovery else [])

    new_items_count = 0
    updated_items_count = 0
    unchanged_items_count = 0
    blocked_sources: list[dict[str, Any]] = []
    parse_errors: list[str] = []
    ai_model_used: Optional[str] = None
    ai_error: Optional[str] = None
    validated_items: list[tuple[FoodHandoffItem, str]] = []

    if discovery_ran:
        user_prompt = (
            f"執行日期（台北時間）：{target_date.isoformat()}\n"
            f"本日排定探索行政區（共 {len(target_districts)} 區）：{', '.join(target_districts)}\n"
            "請針對以上行政區搜尋目前有效且符合 20% 以上優惠門檻之餐飲活動，回傳純 JSON 陣列。"
        )
        ai_res = await discovery_runner(
            system_prompt=active_prompt.system_prompt,
            user_prompt=user_prompt,
            model=active_prompt.ai_model,
        )
        ai_model_used = ai_res.get("model")
        if not ai_res.get("ok"):
            ai_error = str(ai_res.get("error") or "unknown_ai_error")
        else:
            now_tpe = datetime.now(TAIPEI)
            for idx, raw_item in enumerate(ai_res.get("items") or []):
                try:
                    source_url = str(raw_item.get("source_url") or "").strip()
                    if (
                        verify_source_urls
                        and source_url
                        and "vertexaisearch.cloud.google.com" not in source_url
                    ):
                        _, audit = req_router.fetch_with_audit(
                            source_url,
                            method="GET",
                            direct_timeout=5.0,
                            timeout=20.0,
                            blocked_log=blocked_sources,
                        )
                        if audit.get("blocked"):
                            logger.warning("Food source blocked: %s", audit)

                    payload = {
                        "candidate_key": raw_item.get("candidate_key"),
                        "city": raw_item.get("city"),
                        "district": raw_item.get("district"),
                        "merchant": raw_item.get("merchant"),
                        "category": raw_item.get("category"),
                        "offer_summary": raw_item.get("offer_summary"),
                        "offer_type": raw_item.get("offer_type"),
                        "nominal_discount": raw_item.get("nominal_discount"),
                        "fixed_discount_ntd": _to_decimal_or_none(raw_item.get("fixed_discount_ntd")),
                        "original_price_ntd": _to_decimal_or_none(raw_item.get("original_price_ntd")),
                        "offer_price_ntd": _to_decimal_or_none(raw_item.get("offer_price_ntd")),
                        "period_text": raw_item.get("period_text"),
                        "address": raw_item.get("address"),
                        "source_url": source_url,
                        "notes": raw_item.get("notes"),
                        "claim_status": raw_item.get("claim_status") or "COLLECTED_SOURCE_CLAIM",
                        "visibility_status": raw_item.get("visibility_status") or "VISIBLE_SOURCE_ONLY",
                        "first_seen_on": raw_item.get("first_seen_on") or target_date,
                        "claim_deadline_on": raw_item.get("claim_deadline_on"),
                        "redemption_ends_on": raw_item.get("redemption_ends_on"),
                        "offer_ends_on": raw_item.get("offer_ends_on"),
                        "last_positive_on": raw_item.get("last_positive_on") or target_date,
                        "next_refresh_on": raw_item.get("next_refresh_on")
                        or (None if raw_item.get("offer_ends_on") else target_date + timedelta(days=7)),
                        "date_basis": raw_item.get("date_basis")
                        or ("EXPLICIT_END_DATE" if raw_item.get("offer_ends_on") else "NO_END_DATE_7D_REFRESH"),
                        "disclosure": raw_item.get("disclosure") or "公開來源宣稱，未逐項核實，不保證到店可使用",
                        "handoff_updated_at_tpe": now_tpe,
                    }
                    item = FoodHandoffItem.model_validate(payload)
                    item_hash = canonical_food_hash(item.model_dump())
                    validated_items.append((item, item_hash))
                except Exception as exc:
                    parse_errors.append(f"item[{idx}]: {exc}")

    # Step 2：集中執行資料庫效期維護與探索結果寫入
    maintenance = await _run_db_expiry_maintenance(db, run_date=target_date, dry_run=dry_run)
    updated_items_count += maintenance["updated_maintenance_count"]
    unchanged_items_count += maintenance["unchanged_count"]

    for item, item_hash in validated_items:
        existing = await db.scalar(
            select(FoodDiscount).where(FoodDiscount.candidate_key == item.candidate_key)
        )
        if existing is None:
            new_items_count += 1
            if not dry_run:
                row = FoodDiscount(candidate_key=item.candidate_key)
                for k, v in item.model_dump(exclude={"handoff_updated_at_tpe"}).items():
                    setattr(row, k, v)
                row.content_hash = item_hash
                row.details = {"source": "gcp_batch", "batch_id": batch_id}
                row.updated_at = datetime.now(timezone.utc)
                db.add(row)
        elif existing.content_hash != item_hash:
            updated_items_count += 1
            if not dry_run:
                for k, v in item.model_dump(exclude={"handoff_updated_at_tpe"}).items():
                    setattr(existing, k, v)
                existing.content_hash = item_hash
                existing.details = {**(existing.details or {}), "source": "gcp_batch", "batch_id": batch_id}
                existing.updated_at = datetime.now(timezone.utc)
        else:
            unchanged_items_count += 1

    run_metrics = {
        "discovery_ran": discovery_ran,
        "new_items_count": new_items_count,
        "updated_items_count": updated_items_count,
        "expired_items_count": maintenance["expired_count"],
        "blocked_count": len(blocked_sources),
        "parse_error_count": len(parse_errors),
        "ai_error": ai_error,
    }
    suggestions = await generate_prompt_suggestions(
        batch_type="food_discounts",
        current_prompt=active_prompt.system_prompt,
        run_metrics=run_metrics,
        blocked_sources=blocked_sources,
        parse_errors=parse_errors,
    )

    if ai_error and maintenance["total_checked"] == 0:
        status = "FAIL"
    elif ai_error or blocked_sources or parse_errors:
        status = "PARTIAL"
    else:
        status = "PASS"

    mode_label = f"探索 {len(target_districts)} 區 + 效期維護" if discovery_ran else "僅每日效期維護（非探索日）"
    summary = (
        f"[{target_date.isoformat()}] 美食優惠批次（{mode_label}）："
        f"新增 {new_items_count} 筆、更新 {updated_items_count} 筆、"
        f"到期轉態 {maintenance['expired_count']} 筆、阻擋來源 {len(blocked_sources)} 筆"
        + (f"、AI錯誤={ai_error}" if ai_error else "")
    )
    finished_at = datetime.now(timezone.utc)

    report_row = await db.scalar(select(BatchRunReport).where(BatchRunReport.batch_id == batch_id))
    if report_row is None:
        report_row = BatchRunReport(id=str(uuid.uuid4()), batch_id=batch_id)
        if not dry_run:
            db.add(report_row)

    report_row.batch_type = "food_discounts"
    report_row.run_date = target_date
    report_row.status = status
    report_row.trigger_source = trigger_source
    report_row.started_at = started_at
    report_row.finished_at = finished_at
    report_row.new_items_count = new_items_count
    report_row.updated_items_count = updated_items_count
    report_row.expired_items_count = maintenance["expired_count"]
    report_row.unchanged_items_count = unchanged_items_count
    report_row.blocked_count = len(blocked_sources)
    report_row.blocked_sources = blocked_sources
    report_row.ai_prompt_version = active_prompt.version
    report_row.ai_prompt_full = active_prompt.system_prompt
    report_row.ai_model_used = ai_model_used
    report_row.has_prompt_suggestion = bool(suggestions)
    report_row.suggested_prompt_changes = suggestions
    report_row.summary = summary
    report_row.details = {
        "dry_run": dry_run,
        "discovery_ran": discovery_ran,
        "target_districts": target_districts,
        "maintenance": maintenance,
        "parse_errors": parse_errors[:20],
        "ai_error": ai_error,
    }

    if not dry_run:
        db.add(
            ExecutionLog(
                id=str(uuid.uuid4()),
                request_id=batch_id,
                user_sub=f"job:{trigger_source}",
                action_type="batch.food_discounts",
                provider="gcp_cloud_run_job",
                status="success" if status == "PASS" else "partial",
                result=status.lower(),
                entity_type="batch_run_reports",
                entity_id=report_row.id,
                summary=summary[:500],
                finished_at=finished_at,
            )
        )
        await db.commit()

    return report_row
