"""Buy-price calculator for the shop owner.

value = market_price(model, storage, base condition) × (1 + Σ adjustments) − Σ fixed costs
offers = value × (1 − target margin − risk margin), in three tiers (low / fair / max)
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.catalog import Catalog
from app.pricing.config import PricingConfig
from app.pricing.stats import round_to
from app.queries import lookup_market
from app.settings import get_settings

GRADE_ORDER = ["A+", "A", "B", "C", "D"]


@lru_cache
def get_calculator_config() -> dict[str, Any]:
    return load_calculator_config(get_settings().config_dir / "calculator.yaml")


def load_calculator_config(path: Path) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    keys = [s["key"] for s in cfg["sections"]]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate section key in calculator.yaml")
    return cfg


class EvaluateRequest(BaseModel):
    model_key: str
    storage_gb: int
    answers: dict[str, Any] = Field(
        default_factory=dict, description="section key → option key | list[item keys] | number"
    )
    market_price: int | None = Field(None, gt=0, description="override: market median (toman)")
    target_margin: float | None = Field(None, ge=0, le=0.5)


class Adjustment(BaseModel):
    section: str
    label: str
    percent: float
    amount: int
    risk: bool = False


class Market(BaseModel):
    source: str
    condition: str
    sample_size: int | None = None
    confidence: str | None = None
    ask_low: int
    ask_median: int
    ask_high: int
    computed_at: str | None = None


class Offers(BaseModel):
    low: int
    fair: int
    max: int


class EvaluateResult(BaseModel):
    model_key: str
    model_name: str
    storage_gb: int
    market: Market | None
    grade: str | None
    adjustments: list[Adjustment]
    total_adjust: float
    resale: Offers | None
    buy: Offers | None
    margin: float
    expected_profit: int | None
    verdict: Literal["buy", "caution", "reject", "no_data"]
    verdict_text: str
    flags: list[str]
    risks: int


def collect(cfg: dict, answers: dict[str, Any]) -> tuple[list[tuple[str, str, dict]], str, str | None, str]:
    """Resolve answers → list of (section key, label, rule), base condition, worst grade, market variant."""
    picked: list[tuple[str, str, dict]] = []
    base_condition = "like_new"
    market_variant = "all"
    grades: list[str] = []
    for sec in cfg["sections"]:
        key, typ = sec["key"], sec["type"]
        ans = answers.get(key, sec.get("default"))
        if typ == "single":
            opts = {o["key"]: o for o in sec["options"]}
            opt = opts.get(ans) or opts.get(sec.get("default")) or sec["options"][0]
            picked.append((key, f"{sec['title']}: {opt['label']}", opt))
            if opt.get("base_condition"):
                base_condition = opt["base_condition"]
            if opt.get("market_variant"):
                market_variant = opt["market_variant"]
            if opt.get("grade"):
                grades.append(opt["grade"])
        elif typ == "checklist":
            chosen = set(ans or [])
            for item in sec["items"]:
                if item["key"] in chosen:
                    picked.append((key, item["label"], item))
        elif typ == "battery":
            try:
                value = int(ans if ans is not None else sec.get("default", 90))
            except (TypeError, ValueError):
                value = int(sec.get("default", 90))
            value = max(0, min(100, value))
            for band in sec["bands"]:
                if band["min"] <= value <= band["max"]:
                    picked.append((key, f"باتری {value}٪ — {band['label']}", band))
                    break
    worst = max(grades, key=GRADE_ORDER.index) if grades else None
    return picked, base_condition, worst, market_variant


def evaluate(
    req: EvaluateRequest, session: Session, catalog: Catalog, pcfg: PricingConfig, ccfg: dict
) -> EvaluateResult:
    model = catalog.get(req.model_key)
    if model is None:
        raise ValueError(f"unknown model {req.model_key}")
    picked, base_condition, grade, market_variant = collect(ccfg, req.answers)

    market: Market | None = None
    variant_priced = False  # True when the market price already reflects e.g. "unregistered"
    if req.market_price:
        p = req.market_price
        market = Market(
            source="manual",
            condition=base_condition,
            ask_low=int(p * 0.95),
            ask_median=p,
            ask_high=int(p * 1.05),
        )
    else:
        snap, source = None, "none"
        if market_variant != "all":
            snap, source = lookup_market(session, model.key, req.storage_gb, base_condition, market_variant)
            variant_priced = snap is not None and source == "exact"
            if not variant_priced:
                snap, source = None, "none"
        if snap is None:
            snap, source = lookup_market(session, model.key, req.storage_gb, base_condition)
        if snap is not None:
            market = Market(
                source=f"{source}:{snap.variant}" if snap.variant != "all" else source,
                condition=snap.condition,
                sample_size=snap.sample_size,
                confidence=snap.confidence,
                ask_low=snap.ask_low,
                ask_median=snap.ask_median,
                ask_high=snap.ask_high,
                computed_at=snap.computed_at.isoformat() + "Z",
            )

    flags: list[str] = []
    rejects: list[str] = []
    risks = 0
    total = 0.0
    fixed = 0
    adjustments: list[Adjustment] = []
    base = market.ask_median if market else 0
    for sec_key, label, rule in picked:
        pct = float(rule.get("adjust", 0) or 0)
        if variant_priced and rule.get("market_variant") == market_variant:
            pct = 0.0  # already reflected in the variant's own market price
        fix = int(rule.get("fixed", 0) or 0)
        if rule.get("risk"):
            risks += 1
        if rule.get("flag"):
            flags.append(rule["flag"])
        if rule.get("reject"):
            rejects.append(rule.get("flag") or label)
        if pct or fix or rule.get("risk") or rule.get("reject"):
            adjustments.append(
                Adjustment(
                    section=sec_key,
                    label=label,
                    percent=pct,
                    amount=int(base * pct) - fix,
                    risk=bool(rule.get("risk")),
                )
            )
        total += pct
        fixed += fix
    total = max(float(ccfg.get("min_total_adjust", -0.85)), total)

    margin = req.target_margin if req.target_margin is not None else pcfg.shop.margin(base_condition)
    risk_margin = min(
        float(ccfg.get("max_risk_margin", 0.06)), risks * float(ccfg.get("risk_margin_per_flag", 0.01))
    )
    margin_total = margin + risk_margin

    if rejects:
        verdict, text = "reject", "خرید نکنید: " + "، ".join(rejects)
    elif market is None:
        verdict, text = "no_data", "قیمت بازار برای این مدل/حافظه موجود نیست — قیمت بازار را دستی وارد کنید."
    elif total <= float(ccfg.get("caution_total_adjust", -0.30)) or risks >= 4:
        verdict, text = "caution", "با احتیاط بخرید: کسورات یا ریسک دستگاه بالاست."
    elif market.source == "low_sample" or market.confidence in ("low", "insufficient"):
        verdict, text = "caution", "داده بازار برای این مدل/حافظه کم است — قیمت را با بازار حضوری هم چک کنید."
    else:
        verdict, text = "buy", "قابل خرید با قیمت‌های پیشنهادی."

    resale = buy = None
    profit = None
    if market is not None and verdict != "reject":
        step = pcfg.shop.rounding
        factor = 1 + total
        r_low = market.ask_low * factor - fixed
        r_avg = market.ask_median * factor - fixed
        r_high = market.ask_high * factor - fixed
        resale = Offers(low=round_to(r_low, step), fair=round_to(r_avg, step), max=round_to(r_high, step))
        deal = 1 - pcfg.deal_discount
        b_low = r_low * deal * (1 - margin_total)
        b_fair = r_avg * deal * (1 - margin_total)
        b_max = r_high * deal * (1 - margin_total)
        cap = r_avg - pcfg.shop.min_profit  # never pay more than resale − minimum profit
        b_fair = min(b_fair, cap)
        b_max = max(b_fair, min(b_max, cap))
        b_low = min(b_low, b_fair)
        buy = Offers(
            low=max(0, round_to(b_low, step)),
            fair=max(0, round_to(b_fair, step)),
            max=max(0, round_to(b_max, step)),
        )
        profit = resale.fair - buy.fair

    return EvaluateResult(
        model_key=model.key,
        model_name=model.name,
        storage_gb=req.storage_gb,
        market=market,
        grade=grade,
        adjustments=adjustments,
        total_adjust=round(total, 4),
        resale=resale,
        buy=buy,
        margin=round(margin_total, 4),
        expected_profit=profit,
        verdict=verdict,
        verdict_text=text,
        flags=flags,
        risks=risks,
    )
