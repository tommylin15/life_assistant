"""台灣官方活動 GCP DB-First 每日批次服務（淘汰 Excel 與 rclone）。"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import logging
import re
from typing import Any, Optional
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.curated import identity
from app.models.batch_report import BatchRunReport
from app.models.curated import CuratedActivity
from app.models.execution_log import ExecutionLog
from app.services.batch_ai_client import generate_prompt_suggestions, run_grounded_json_discovery
from app.services.batch_prompts import get_active_prompt
from app.services.curated_dedup import find_canonical_parent
from app.services.curated_handoff import BUSINESS_FIELDS, HandoffItem
from app.services.tw_request_router import TWRequestRouter

logger = logging.getLogger(__name__)
TAIPEI = timezone(timedelta(hours=8))

# 台灣官方活動核心種子來源（海外 IP 阻擋網域會經由 TWRequestRouter 自動切 shared-tw-proxy）
OFFICIAL_EVENT_SOURCES: list[dict[str, str]] = [
    {"name": "文化部全國藝文活動", "url": "https://cloud.culture.tw/frontsite/trans/SearchShowAction.do?method=doFindTypeJ&category=all"},
    {"name": "交通部觀光署觀光活動", "url": "https://media.taiwan.net.tw/XMLReleaseALL_public/activity_C_f.json"},
    {"name": "臺北市政府文化局", "url": "https://culture.gov.taipei/"},
    {"name": "新北市政府文化局", "url": "https://www.culture.ntpc.gov.tw/"},
    {"name": "臺中觀光旅遊網", "url": "https://travel.taichung.gov.tw/"},
    {"name": "台南旅遊網", "url": "https://www.twtainan.net/"},
    {"name": "新竹市觀光旅遊網", "url": "https://tourism.hccg.gov.tw/"},
    {"name": "林業及自然保育署", "url": "https://www.forest.gov.tw/"},
]


def _canonical_event_hash(item: HandoffItem) -> str:
    payload = item.model_dump(mode="json", exclude={"handoff_updated_at_tpe"})
    filtered = {k: payload.get(k) for k in BUSINESS_FIELDS}
    raw = json.dumps(filtered, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _to_decimal_or_none(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return Decimal(str(value))


def _summarize_response_text(raw_text: str, limit: int = 800) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", raw_text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:limit]


async def run_tw_events_gcp_batch(
    db: AsyncSession,
    *,
    run_date: Optional[date] = None,
    force_discovery: bool = False,
    dry_run: bool = False,
    trigger_source: str = "cloud_scheduler",
    router: Optional[TWRequestRouter] = None,
    sources: Optional[list[dict[str, str]]] = None,
    discovery_runner=run_grounded_json_discovery,
) -> BatchRunReport:
    """執行台灣活動 GCP DB-First 每日批次，並產出 BatchRunReport。"""
    started_at = datetime.now(timezone.utc)
    target_date = run_date or datetime.now(TAIPEI).date()
    batch_id = f"TW-EVENTS-GCP-{target_date.strftime('%Y%m%d')}"
    req_router = router or TWRequestRouter()
    seed_sources = sources if sources is not None else OFFICIAL_EVENT_SOURCES

    active_prompt = await get_active_prompt(db, "tw_events")

    blocked_sources: list[dict[str, Any]] = []
    source_digests: list[dict[str, str]] = []
    proxy_used_domains: list[str] = []

    # Step 1：抓取官方活動來源，海外阻擋網域自動透過 TWRequestRouter 切 shared-tw-proxy
    for src in seed_sources:
        url = src["url"]
        resp, audit = req_router.fetch_with_audit(
            url,
            method="GET",
            direct_timeout=5.0,
            timeout=25.0,
            blocked_log=blocked_sources,
        )
        if audit.get("route_used") == "TW_PROXY" and audit.get("domain"):
            proxy_used_domains.append(str(audit["domain"]))
        if resp is not None and not audit.get("blocked"):
            excerpt = _summarize_response_text(resp.text, limit=600)
            source_digests.append(
                {
                    "name": src["name"],
                    "url": url,
                    "route_used": str(audit.get("route_used", "DIRECT")),
                    "excerpt": excerpt,
                }
            )

    # Step 2：程式化呼叫 Gemini 探索與結構化萃取
    new_items_count = 0
    updated_items_count = 0
    unchanged_items_count = 0
    parse_errors: list[str] = []
    ai_model_used: Optional[str] = None
    ai_error: Optional[str] = None

    user_prompt = (
        f"執行日期（台北時間）：{target_date.isoformat()}\n"
        f"模式：{'強制全量探索' if force_discovery else '每日定期探索'}\n"
        f"本次成功連線之官方來源摘要（共 {len(source_digests)} 筆，另有 {len(blocked_sources)} 筆來源遭阻擋）：\n"
        f"{json.dumps(source_digests, ensure_ascii=False)}\n"
        "請結合上述官方摘要與 Google 搜尋，整理今日最新或高價值台灣活動，回傳純 JSON 陣列。"
    )
    ai_res = await discovery_runner(
        system_prompt=active_prompt.system_prompt,
        user_prompt=user_prompt,
    )
    ai_model_used = ai_res.get("model")

    if not ai_res.get("ok"):
        ai_error = str(ai_res.get("error") or "unknown_ai_error")
    else:
        now_tpe = datetime.now(TAIPEI)
        for idx, raw_item in enumerate(ai_res.get("items") or []):
            try:
                payload = {
                    "event_key": raw_item.get("event_key"),
                    "parent_event_key": raw_item.get("parent_event_key") or raw_item.get("event_key"),
                    "record_type": raw_item.get("record_type") or "main",
                    "title": raw_item.get("title"),
                    "city": raw_item.get("city"),
                    "district": raw_item.get("district"),
                    "category": raw_item.get("category"),
                    "organizer": raw_item.get("organizer") or "未註明主辦單位",
                    "start_at_tpe": raw_item.get("start_at_tpe"),
                    "end_at_tpe": raw_item.get("end_at_tpe"),
                    "venue": raw_item.get("venue"),
                    "official_url": raw_item.get("official_url"),
                    "registration_url": raw_item.get("registration_url"),
                    "source_url": raw_item.get("source_url"),
                    "importance_star": int(raw_item.get("importance_star") or 3),
                    "opportunity_type": raw_item.get("opportunity_type") or "一般活動",
                    "registration_open_at_tpe": raw_item.get("registration_open_at_tpe"),
                    "registration_deadline_at_tpe": raw_item.get("registration_deadline_at_tpe"),
                    "nonrefundable_cost_ntd": _to_decimal_or_none(raw_item.get("nonrefundable_cost_ntd")),
                    "refundable_deposit_ntd": _to_decimal_or_none(raw_item.get("refundable_deposit_ntd")),
                    "verified_benefit_ntd": _to_decimal_or_none(raw_item.get("verified_benefit_ntd")),
                    "eligibility_limit": raw_item.get("eligibility_limit"),
                    "evidence_summary": raw_item.get("evidence_summary"),
                    "verified_at_tpe": raw_item.get("verified_at_tpe"),
                    "verification_status": raw_item.get("verification_status") or "unknown",
                    "handoff_updated_at_tpe": now_tpe,
                }
                item = HandoffItem.model_validate(payload)
                version = _canonical_event_hash(item)
                incoming = item.curated()

                existing = await db.scalar(
                    select(CuratedActivity).where(CuratedActivity.handoff_event_key == item.event_key)
                )
                if existing is None:
                    existing = await db.get(CuratedActivity, identity(incoming))
                    if existing is not None and existing.handoff_event_key not in (None, item.event_key):
                        raise ValueError("legacy_identity_conflict")

                if existing is None:
                    new_items_count += 1
                    if not dry_run:
                        row = CuratedActivity(
                            identity_key=hashlib.sha256(("chatgpt_drive_handoff\n" + item.event_key).encode()).hexdigest()
                        )
                        for k, v in incoming.model_dump().items():
                            setattr(row, k, v)
                        row.handoff_event_key = item.event_key
                        row.parent_event_key = item.parent_event_key
                        row.content_hash = version
                        row.handoff_details = item.model_dump(mode="json")

                        if item.record_type == "main" and item.parent_event_key == item.event_key and item.city:
                            city_rows = (
                                await db.scalars(select(CuratedActivity).where(CuratedActivity.city == item.city))
                            ).all()
                            canonical = find_canonical_parent(
                                [
                                    {
                                        "event_key": ex.handoff_event_key,
                                        "parent_event_key": ex.parent_event_key,
                                        "title": ex.title,
                                        "city": ex.city,
                                        "starts_on": ex.starts_on,
                                        "ends_on": ex.ends_on,
                                    }
                                    for ex in city_rows
                                    if ex.handoff_event_key != item.event_key
                                ],
                                {
                                    "title": item.title,
                                    "city": item.city,
                                    "starts_on": incoming.starts_on,
                                    "ends_on": incoming.ends_on,
                                },
                            )
                            if canonical:
                                target_parent = canonical.get("parent_event_key") or canonical.get("event_key") or item.event_key
                                row.parent_event_key = target_parent
                                row.handoff_details["parent_event_key"] = target_parent
                                row.handoff_details["record_type"] = "session"

                        row.updated_at = datetime.now(timezone.utc)
                        db.add(row)
                elif existing.content_hash != version:
                    updated_items_count += 1
                    if not dry_run:
                        for k, v in incoming.model_dump().items():
                            setattr(existing, k, v)
                        existing.handoff_event_key = item.event_key
                        existing.parent_event_key = item.parent_event_key
                        existing.content_hash = version
                        existing.handoff_details = item.model_dump(mode="json")
                        existing.updated_at = datetime.now(timezone.utc)
                else:
                    unchanged_items_count += 1
            except Exception as exc:
                parse_errors.append(f"item[{idx}]: {exc}")

    # Step 3：統計已過期活動筆數並產生批次報告
    expired_items_count = int(
        (
            await db.scalar(
                select(func.count())
                .select_from(CuratedActivity)
                .where(CuratedActivity.ends_on.is_not(None), CuratedActivity.ends_on < target_date)
            )
        )
        or 0
    )

    run_metrics = {
        "discovery_ran": True,
        "new_items_count": new_items_count,
        "updated_items_count": updated_items_count,
        "expired_items_count": expired_items_count,
        "blocked_count": len(blocked_sources),
        "parse_error_count": len(parse_errors),
        "ai_error": ai_error,
    }
    suggestions = await generate_prompt_suggestions(
        batch_type="tw_events",
        current_prompt=active_prompt.system_prompt,
        run_metrics=run_metrics,
        blocked_sources=blocked_sources,
        parse_errors=parse_errors,
    )

    if ai_error and len(source_digests) == 0:
        status = "FAIL"
    elif ai_error or blocked_sources or parse_errors:
        status = "PARTIAL"
    else:
        status = "PASS"

    summary = (
        f"[{target_date.isoformat()}] 台灣活動批次："
        f"新增 {new_items_count} 筆、更新 {updated_items_count} 筆、"
        f"已到期活動 {expired_items_count} 筆、阻擋來源 {len(blocked_sources)} 筆"
        + (f"、AI錯誤={ai_error}" if ai_error else "")
    )
    finished_at = datetime.now(timezone.utc)

    report_row = await db.scalar(select(BatchRunReport).where(BatchRunReport.batch_id == batch_id))
    if report_row is None:
        report_row = BatchRunReport(id=str(uuid.uuid4()), batch_id=batch_id)
        if not dry_run:
            db.add(report_row)

    report_row.batch_type = "tw_events"
    report_row.run_date = target_date
    report_row.status = status
    report_row.trigger_source = trigger_source
    report_row.started_at = started_at
    report_row.finished_at = finished_at
    report_row.new_items_count = new_items_count
    report_row.updated_items_count = updated_items_count
    report_row.expired_items_count = expired_items_count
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
        "sources_checked": len(seed_sources),
        "sources_succeeded": len(source_digests),
        "proxy_used_domains": sorted(set(proxy_used_domains)),
        "parse_errors": parse_errors[:20],
        "ai_error": ai_error,
    }

    if not dry_run:
        db.add(
            ExecutionLog(
                id=str(uuid.uuid4()),
                request_id=batch_id,
                user_sub=f"job:{trigger_source}",
                action_type="batch.tw_events",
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
