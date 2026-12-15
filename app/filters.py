"""Ad scope filters editable from the panel: max ad age and price ranges (global + per model).

Defaults come from ``config/pricing.yaml`` → ``window``; values saved in the panel are stored in the
``app_settings`` table and take precedence.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from app.models import AppSetting, utcnow
from app.pricing.config import PricingConfig

SETTINGS_KEY = "ad_filters"


class PriceRange(BaseModel):
    min: int | None = Field(None, ge=0)
    max: int | None = Field(None, ge=0)

    @model_validator(mode="after")
    def _ordered(self):
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("حداقل قیمت نباید از حداکثر بیشتر باشد")
        return self

    def contains(self, price: int) -> bool:
        return (self.min is None or price >= self.min) and (self.max is None or price <= self.max)


class AdFilters(BaseModel):
    max_age_days: float = Field(3, gt=0, le=60, description="only ads published within this many days")
    price: PriceRange = PriceRange()
    model_prices: dict[str, PriceRange] = Field(default_factory=dict)

    def cutoff(self, now: datetime) -> datetime:
        return now - timedelta(days=self.max_age_days)

    def range_for(self, model_key: str) -> PriceRange:
        return self.model_prices.get(model_key) or self.price


def default_filters(cfg: PricingConfig) -> AdFilters:
    return AdFilters.model_validate(cfg.window)


def load_filters(session: Session, cfg: PricingConfig) -> AdFilters:
    row = session.get(AppSetting, SETTINGS_KEY)
    base = cfg.window.copy()
    if row and row.value:
        base.update(row.value)
    return AdFilters.model_validate(base)


def save_filters(session: Session, filters: AdFilters) -> AdFilters:
    data = filters.model_dump()
    data["model_prices"] = {
        k: v for k, v in data["model_prices"].items() if v["min"] is not None or v["max"] is not None
    }
    row = session.get(AppSetting, SETTINGS_KEY)
    if row is None:
        session.add(AppSetting(key=SETTINGS_KEY, value=data, updated_at=utcnow()))
    else:
        row.value = data
        row.updated_at = utcnow()
    session.flush()
    return AdFilters.model_validate(data)
