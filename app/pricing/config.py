"""Typed loader for config/pricing.yaml."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from app.settings import get_settings
from app.textnorm import normalize


class Percentiles(BaseModel):
    low: float = 15
    avg: float = 50
    high: float = 85


class Confidence(BaseModel):
    high: int = 15
    medium: int = 6
    low: int = 3


class Outliers(BaseModel):
    min_price: int = 3_000_000
    max_price: int = 3_000_000_000
    band_min_ratio: float = 0.45
    band_max_ratio: float = 2.1
    mad_threshold: float = 3.0
    mad_zero_band: float = 0.12
    dedupe: bool = True


class Shop(BaseModel):
    sell_premium: dict[str, float] = Field(default_factory=lambda: {"all": 0.0})
    buy_margin: dict[str, float] = Field(
        default_factory=lambda: {"new": 0.04, "like_new": 0.08, "used": 0.11, "all": 0.08}
    )
    min_profit: int = 2_000_000
    rounding: int = 100_000

    def margin(self, condition: str) -> float:
        return self.buy_margin.get(condition, self.buy_margin.get("all", 0.08))

    def premium(self, condition: str) -> float:
        return self.sell_premium.get(condition, self.sell_premium.get("all", 0.0))


class Deals(BaseModel):
    enabled: bool = True
    max_items: int = 200


class Filters(BaseModel):
    exclude_installment: bool = True
    exclude_non_original: bool = True
    exclude_buyer_ads: bool = True
    exclude_multi_model: bool = True
    exclude_model_mismatch: bool = True
    exclude_parts: bool = True
    exclude_exchange_only: bool = True
    exclude_defects: bool = True
    exclude_shop_ads: bool = False


class FlagRule(BaseModel):
    major: bool = False
    negatable: bool = True
    ignore_near: list[str] = Field(default_factory=list)
    patterns: list[str]
    compiled: list[re.Pattern] = Field(default_factory=list, exclude=True)

    model_config = {"arbitrary_types_allowed": True}


class PricingConfig(BaseModel):
    percentiles: Percentiles = Percentiles()
    confidence: Confidence = Confidence()
    outliers: Outliers = Outliers()
    deal_discount: float = 0.02
    shop: Shop = Shop()
    deals: Deals = Deals()
    filters: Filters = Filters()
    variants: list[str] = Field(default_factory=lambda: ["all"])
    window: dict = Field(default_factory=lambda: {"max_age_days": 3})
    keywords: dict[str, list[str]] = Field(default_factory=dict)
    flags: dict[str, FlagRule] = Field(default_factory=dict)

    model_config = {"arbitrary_types_allowed": True}

    def prepare(self) -> PricingConfig:
        """Normalize keywords and compile flag regexes once."""
        self.keywords = {k: [normalize(w) for w in v] for k, v in self.keywords.items()}
        for rule in self.flags.values():
            rule.compiled = [re.compile(normalize(p)) for p in rule.patterns]
            rule.ignore_near = [normalize(w) for w in rule.ignore_near]
        if "all" not in self.variants:
            self.variants.insert(0, "all")
        return self

    def kw(self, name: str) -> list[str]:
        return self.keywords.get(name, [])


def load_pricing_config(path: Path) -> PricingConfig:
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    return PricingConfig.model_validate(data).prepare()


@lru_cache
def get_pricing_config() -> PricingConfig:
    return load_pricing_config(get_settings().config_dir / "pricing.yaml")
