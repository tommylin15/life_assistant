"""Persistent geocode cache shared across curated activities and food discounts."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Index, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class GeoLocation(Base):
    __tablename__ = "geo_locations"
    __table_args__ = (
        Index("ix_geo_locations_precision", "precision"),
        Index("ix_geo_locations_city_district", "city", "district"),
    )

    location_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    city: Mapped[str | None] = mapped_column(String(64))
    district: Mapped[str | None] = mapped_column(String(100))
    raw_query: Mapped[str] = mapped_column(String(600), nullable=False)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6), nullable=True)
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6), nullable=True)
    precision: Mapped[str] = mapped_column(String(32), nullable=False, default="unmapped")
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="none")
    formatted_address: Mapped[str | None] = mapped_column(String(600), nullable=True)
    google_place_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ok")
    geocoded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
