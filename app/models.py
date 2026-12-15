"""ORM models."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Listing(Base):
    """A Divar ad. Raw fields are kept so listings can be re-classified when rules change."""

    __tablename__ = "listings"

    token: Mapped[str] = mapped_column(String(32), primary_key=True)
    city_id: Mapped[str] = mapped_column(String(16), index=True)
    model_key: Mapped[str] = mapped_column(String(48), index=True)

    # ── raw data ──
    title: Mapped[str] = mapped_column(String(300), default="")
    description: Mapped[str | None] = mapped_column(Text)
    attrs: Mapped[dict | None] = mapped_column(JSON)  # Divar structured fields {title: value}
    price_text: Mapped[str | None] = mapped_column(String(64))
    search_condition: Mapped[str | None] = mapped_column(String(64))
    red_text: Mapped[str | None] = mapped_column(String(128))
    district: Mapped[str | None] = mapped_column(String(128))
    image_url: Mapped[str | None] = mapped_column(String(500))
    is_shop: Mapped[bool] = mapped_column(Boolean, default=False)
    is_promoted: Mapped[bool] = mapped_column(Boolean, default=False)

    # ── parsed / classified ──
    price: Mapped[int | None] = mapped_column(BigInteger, index=True)
    storage_gb: Mapped[int | None] = mapped_column(Integer, index=True)
    ram_gb: Mapped[int | None] = mapped_column(Integer)
    color: Mapped[str | None] = mapped_column(String(48))
    condition: Mapped[str | None] = mapped_column(
        String(16), index=True
    )  # new | like_new | used | needs_repair
    sim_count: Mapped[int | None] = mapped_column(Integer)
    is_original: Mapped[bool | None] = mapped_column(Boolean)
    part_region: Mapped[str | None] = mapped_column(String(8))  # CH ZA LL EU JP AE OTHER
    registered: Mapped[bool | None] = mapped_column(Boolean)
    not_active: Mapped[bool | None] = mapped_column(Boolean)
    battery_health: Mapped[int | None] = mapped_column(Integer)
    battery_cycles: Mapped[int | None] = mapped_column(Integer)
    body_status: Mapped[str | None] = mapped_column(String(64))
    screen_status: Mapped[str | None] = mapped_column(String(64))
    camera_status: Mapped[str | None] = mapped_column(String(64))
    has_box: Mapped[bool | None] = mapped_column(Boolean)
    has_warranty: Mapped[bool | None] = mapped_column(Boolean)
    installment: Mapped[bool | None] = mapped_column(Boolean)
    exchange: Mapped[bool | None] = mapped_column(Boolean)
    flags: Mapped[list | None] = mapped_column(JSON)

    included: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    exclude_reason: Mapped[str | None] = mapped_column(String(32))
    stat_outlier: Mapped[bool] = mapped_column(Boolean, default=False)
    is_duplicate: Mapped[bool] = mapped_column(Boolean, default=False)

    # ── lifecycle ──
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    detail_fetched_at: Mapped[datetime | None] = mapped_column(DateTime)
    price_changed_at: Mapped[datetime | None] = mapped_column(DateTime)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime)
    removed: Mapped[bool] = mapped_column(Boolean, default=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)  # «انتشار آگهی» (UTC)
    sort_date: Mapped[datetime | None] = mapped_column(DateTime)  # Divar list order time (publish / bump)
    ad_city_id: Mapped[str | None] = mapped_column(
        String(16)
    )  # city on the ad itself (ads can be shipped from elsewhere)

    __table_args__ = (Index("ix_listing_segment", "model_key", "storage_gb", "condition"),)


class PriceObservation(Base):
    """Price history of an individual listing (recorded whenever the price changes)."""

    __tablename__ = "price_observations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token: Mapped[str] = mapped_column(ForeignKey("listings.token", ondelete="CASCADE"), index=True)
    price: Mapped[int | None] = mapped_column(BigInteger)
    observed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ScrapeRun(Base):
    __tablename__ = "scrape_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trigger: Mapped[str] = mapped_column(String(16), default="scheduled")  # scheduled | manual | cli
    status: Mapped[str] = mapped_column(
        String(16), default="running", index=True
    )  # running|success|partial|failed
    owner: Mapped[str | None] = mapped_column(String(80))  # "host:pid" of the process running it
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    search_requests: Mapped[int] = mapped_column(Integer, default=0)
    detail_requests: Mapped[int] = mapped_column(Integer, default=0)
    listings_seen: Mapped[int] = mapped_column(Integer, default=0)
    listings_new: Mapped[int] = mapped_column(Integer, default=0)
    listings_included: Mapped[int] = mapped_column(Integer, default=0)
    pending_details: Mapped[int] = mapped_column(Integer, default=0)
    snapshots: Mapped[int] = mapped_column(Integer, default=0)
    deals: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str | None] = mapped_column(Text)


class PriceSnapshot(Base):
    """Computed 3-tier prices of one segment at one point in time.

    storage_gb = 0 means "all storages"; condition/variant = "all" means no filter.
    """

    __tablename__ = "price_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("scrape_runs.id", ondelete="CASCADE"), index=True)
    computed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    model_key: Mapped[str] = mapped_column(String(48))
    storage_gb: Mapped[int] = mapped_column(Integer, default=0)
    condition: Mapped[str] = mapped_column(String(16), default="all")
    variant: Mapped[str] = mapped_column(String(24), default="all")

    sample_size: Mapped[int] = mapped_column(Integer)
    raw_size: Mapped[int] = mapped_column(Integer)
    confidence: Mapped[str] = mapped_column(String(16))

    # market asking prices (Divar)
    ask_min: Mapped[int] = mapped_column(BigInteger)
    ask_low: Mapped[int] = mapped_column(BigInteger)
    ask_median: Mapped[int] = mapped_column(BigInteger)
    ask_high: Mapped[int] = mapped_column(BigInteger)
    ask_max: Mapped[int] = mapped_column(BigInteger)
    ask_mean: Mapped[int] = mapped_column(BigInteger)
    dispersion: Mapped[float] = mapped_column(Float, default=0.0)  # IQR / median

    # shop prices
    sell_low: Mapped[int] = mapped_column(BigInteger)
    sell_avg: Mapped[int] = mapped_column(BigInteger)
    sell_high: Mapped[int] = mapped_column(BigInteger)
    buy_low: Mapped[int] = mapped_column(BigInteger)
    buy_avg: Mapped[int] = mapped_column(BigInteger)
    buy_high: Mapped[int] = mapped_column(BigInteger)

    __table_args__ = (
        Index("ix_snapshot_segment", "model_key", "storage_gb", "condition", "variant", "computed_at"),
    )


class AppSetting(Base):
    """Key/value settings edited from the panel (override config/pricing.yaml defaults)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
