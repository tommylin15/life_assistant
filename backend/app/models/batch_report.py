"""GCP 每日批次執行報告與 AI 執行指令設定模型（DB-First 架構）。"""
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Index, Integer, JSON, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class BatchRunReport(Base):
    """每日美食優惠與台灣活動批次執行報告。"""

    __tablename__ = "batch_run_reports"
    __table_args__ = (
        Index("ix_batch_run_reports_type_date", "batch_type", "run_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    batch_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    run_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    batch_id: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    trigger_source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="cloud_scheduler"
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    new_items_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_items_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expired_items_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unchanged_items_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocked_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 紀錄被阻擋來源明細：{domain, url, status_code, reason, route_used, error}
    blocked_sources: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    ai_prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    # 儲存當次執行所使用的完整 AI 指令快照，供管理中心檢視與比對修正
    ai_prompt_full: Mapped[str] = mapped_column(Text, nullable=False)
    ai_model_used: Mapped[str | None] = mapped_column(String(120))
    has_prompt_suggestion: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    # 建議修正項目清單：{title, reason, suggested_instruction, affected_domains}
    suggested_prompt_changes: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class BatchPromptConfig(Base):
    """可於管理中心檢視與微調的批次 AI 執行指令設定。"""

    __tablename__ = "batch_prompt_configs"

    batch_type: Mapped[str] = mapped_column(String(40), primary_key=True)
    version: Mapped[str] = mapped_column(String(64), nullable=False, default="v1")
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    # 管理者指定的 Gemini 模型名稱；若為 None 則由系統自動選擇最新穩定（非 Lite）模型
    ai_model: Mapped[str | None] = mapped_column(String(120))
    updated_by: Mapped[str | None] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
