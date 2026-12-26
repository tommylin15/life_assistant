"""Independent per-user Life Calendar events and Google/ICS sync settings."""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class LifeCalendarEvent(Base):
    __tablename__ = "life_calendar_events"
    __table_args__ = (
        Index("ix_life_calendar_events_user_start_end", "user_sub", "start_at", "end_at"),
        Index("ix_life_calendar_events_user_source", "user_sub", "source_kind", "source_ref"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    location: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    all_day: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    start_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    end_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    recurrence: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    source_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    source_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    google_event_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class LifeCalendarSyncSetting(Base):
    __tablename__ = "life_calendar_sync_settings"
    __table_args__ = (
        Index("ix_life_calendar_sync_feed_token", "feed_token", unique=True),
    )

    user_sub: Mapped[str] = mapped_column(String(255), primary_key=True)
    feed_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    external_ical_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
