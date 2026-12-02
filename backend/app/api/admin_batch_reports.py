"""Admin 專用：每日批次報告檢視與完整 AI 執行指令管理 API。"""
from datetime import datetime, timezone
import re
from typing import Literal
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.ui_policies import owner_only
from app.db.session import get_db
from app.errors import current_request_id
from app.models.batch_report import BatchPromptConfig, BatchRunReport
from app.models.execution_log import ExecutionLog
from app.services.batch_ai_client import list_available_gemini_models
from app.services.batch_prompts import BATCH_PROMPT_TITLES, DEFAULT_PROMPTS, get_active_prompt

router = APIRouter(prefix="/admin", tags=["admin-batch-reports"])


class BatchPromptUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    system_prompt: str | None = Field(default=None, min_length=20, max_length=32000)
    version: str | None = Field(default=None, min_length=1, max_length=64)
    ai_model: str | None = Field(default=None, max_length=120)


def _next_custom_version(current_version: str) -> str:
    match = re.search(r"custom-v(\d+)$", current_version)
    if match:
        return f"custom-v{int(match.group(1)) + 1}"
    return "custom-v1"


def _serialize_report(row: BatchRunReport) -> dict:
    return {
        "id": row.id,
        "batch_type": row.batch_type,
        "title": BATCH_PROMPT_TITLES.get(row.batch_type, row.batch_type),
        "run_date": row.run_date.isoformat(),
        "batch_id": row.batch_id,
        "status": row.status,
        "trigger_source": row.trigger_source,
        "new_items_count": row.new_items_count,
        "updated_items_count": row.updated_items_count,
        "expired_items_count": row.expired_items_count,
        "unchanged_items_count": row.unchanged_items_count,
        "blocked_count": row.blocked_count,
        "blocked_sources": row.blocked_sources or [],
        "has_prompt_suggestion": row.has_prompt_suggestion,
        "suggested_prompt_changes": row.suggested_prompt_changes or [],
        "ai_prompt_version": row.ai_prompt_version,
        "ai_prompt_full": row.ai_prompt_full,
        "ai_model_used": row.ai_model_used,
        "summary": row.summary,
        "details": row.details or {},
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }


def _serialize_prompt(prompt_info) -> dict:
    return {
        "batch_type": prompt_info.batch_type,
        "title": prompt_info.title,
        "version": prompt_info.version,
        "system_prompt": prompt_info.system_prompt,
        "ai_model": prompt_info.ai_model,
        "is_custom": prompt_info.is_custom,
        "updated_at": prompt_info.updated_at.isoformat() if prompt_info.updated_at else None,
        "updated_by": prompt_info.updated_by,
    }


@router.get("/batch-reports", dependencies=[Depends(owner_only)])
async def list_batch_reports(
    response: Response,
    batch_type: Literal["food_discounts", "tw_events"] | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """取得每日美食與活動批次報告（含新增筆數、被阻擋來源與新建議 AI 指令）。"""
    stmt = select(BatchRunReport)
    if batch_type:
        stmt = stmt.where(BatchRunReport.batch_type == batch_type)
    stmt = stmt.order_by(desc(BatchRunReport.run_date), desc(BatchRunReport.created_at)).limit(limit)
    rows = (await db.scalars(stmt)).all()
    response.headers["Cache-Control"] = "no-store"
    items = [_serialize_report(r) for r in rows]
    return {"items": items, "count": len(items)}


@router.get("/batch-prompts", dependencies=[Depends(owner_only)])
async def list_batch_prompts(
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """取得目前生效的完整 AI 執行指令與 Gemini 可用模型清單（供 Admin 檢視與切換）。"""
    items = []
    for bt in ("food_discounts", "tw_events"):
        active = await get_active_prompt(db, bt)
        items.append(_serialize_prompt(active))
    model_catalog = await list_available_gemini_models()
    response.headers["Cache-Control"] = "no-store"
    return {
        "items": items,
        "available_models": model_catalog["models"],
        "auto_recommended_model": model_catalog["auto_recommended_model"],
        "models_source": model_catalog["source"],
    }


@router.put("/batch-prompts/{batch_type}")
async def update_batch_prompt(
    batch_type: Literal["food_discounts", "tw_events"],
    body: BatchPromptUpdateIn,
    response: Response,
    user: dict = Depends(owner_only),
    db: AsyncSession = Depends(get_db),
):
    """由 Admin 更新完整 AI 執行指令或指定 Gemini 模型並寫入稽核紀錄。"""
    if batch_type not in BATCH_PROMPT_TITLES:
        raise HTTPException(404, "unknown_batch_type")

    has_prompt_update = body.system_prompt is not None
    has_model_update = "ai_model" in body.model_fields_set
    if not has_prompt_update and not has_model_update:
        raise HTTPException(422, "missing_update_fields")

    now = datetime.now(timezone.utc)
    existing = await db.scalar(
        select(BatchPromptConfig).where(BatchPromptConfig.batch_type == batch_type)
    )
    cleaned_model = (body.ai_model or "").strip() or None if has_model_update else None

    if existing is None:
        new_version = body.version or ("custom-v1" if has_prompt_update else "default-v1")
        existing = BatchPromptConfig(
            batch_type=batch_type,
            version=new_version,
            system_prompt=body.system_prompt if has_prompt_update else DEFAULT_PROMPTS[batch_type],
            ai_model=cleaned_model if has_model_update else None,
            updated_by=user.get("email") or user.get("sub"),
            updated_at=now,
        )
        db.add(existing)
    else:
        if has_prompt_update:
            existing.version = body.version or _next_custom_version(existing.version)
            existing.system_prompt = body.system_prompt
        elif body.version:
            existing.version = body.version
        if has_model_update:
            existing.ai_model = cleaned_model
        existing.updated_by = user.get("email") or user.get("sub")
        existing.updated_at = now

    db.add(
        ExecutionLog(
            id=str(uuid.uuid4()),
            request_id=current_request_id(),
            user_sub=str(user.get("sub") or "owner"),
            action_type=f"admin.batch_prompt.{batch_type}",
            provider="life_assistant",
            status="success",
            result="updated",
            entity_type="batch_prompt_configs",
            entity_id=batch_type,
            summary=f"version={existing.version}, ai_model={existing.ai_model or 'auto'}",
            finished_at=now,
        )
    )
    await db.commit()
    active = await get_active_prompt(db, batch_type)
    response.headers["Cache-Control"] = "no-store"
    return _serialize_prompt(active)
