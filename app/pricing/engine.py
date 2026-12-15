"""Compute 3-tier buy/sell prices for every segment from the active, valid listings.

Pipeline per run:
  1. take listings that passed rule filters and were seen inside the stats window
  2. drop duplicates (same model/storage/condition/price/title)
  3. band filter vs. median of the same model+condition (gross errors, e.g. down-payment prices)
  4. MAD filter inside each model+storage+condition group (subtle outliers)
  5. percentiles → asking low/median/high → shop sell & buy prices
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Listing, PriceSnapshot
from app.pricing.config import PricingConfig
from app.pricing.stats import mad_outlier_mask, median, round_to, summarize
from app.textnorm import normalize

log = logging.getLogger(__name__)


def market_of(l: Listing) -> str:
    """Iran's market is split by registration (Hamta): unregistered phones trade ~30-40 % cheaper,
    so the two are priced as separate markets. Unstated = the regular (registered) market."""
    return "unregistered" if l.registered is False else "registered"


# "all" = the regular registered market. Every other variant except "unregistered" is a subset of it.
VARIANT_PREDICATES: dict[str, Callable[[Listing], bool]] = {
    "all": lambda l: market_of(l) == "registered",
    "registered": lambda l: l.registered is True,
    "unregistered": lambda l: market_of(l) == "unregistered",
    "part_ch": lambda l: market_of(l) == "registered" and l.part_region == "CH",
    "part_za": lambda l: market_of(l) == "registered" and l.part_region == "ZA",
    "part_ll": lambda l: market_of(l) == "registered" and l.part_region == "LL",
    "dual_sim": lambda l: market_of(l) == "registered" and l.sim_count == 2,
    "individual": lambda l: market_of(l) == "registered" and not l.is_shop,
    "shop": lambda l: market_of(l) == "registered" and bool(l.is_shop),
}


@dataclass
class ShopPrices:
    sell_low: int
    sell_avg: int
    sell_high: int
    buy_low: int
    buy_avg: int
    buy_high: int


def shop_prices(low: float, avg: float, high: float, condition: str, cfg: PricingConfig) -> ShopPrices:
    shop = cfg.shop
    step = shop.rounding
    premium = 1 + shop.premium(condition)
    s_low, s_avg, s_high = (round_to(x * premium, step) for x in (low, avg, high))
    factor = (1 - cfg.deal_discount) * (1 - shop.margin(condition))
    buys = []
    for sell in (s_low, s_avg, s_high):
        buy = min(sell * factor, sell - shop.min_profit)
        buys.append(max(0, round_to(buy, step)))
    b_low, b_avg, b_high = sorted(buys)
    return ShopPrices(s_low, s_avg, s_high, b_low, b_avg, b_high)


def confidence_label(n: int, cfg: PricingConfig) -> str:
    c = cfg.confidence
    if n >= c.high:
        return "high"
    if n >= c.medium:
        return "medium"
    if n >= c.low:
        return "low"
    return "insufficient"


def _dedupe_key(l: Listing) -> tuple:
    return (l.model_key, l.storage_gb, l.condition, l.price, normalize(l.title)[:40])


def clean_listings(listings: Iterable[Listing], cfg: PricingConfig) -> tuple[list[Listing], list[Listing]]:
    """Return (pre, clean): de-duplicated valid listings and the subset that survived outlier removal.

    Side effect: sets ``stat_outlier`` / ``is_duplicate`` on the listing objects.
    """
    o = cfg.outliers
    pre: list[Listing] = []
    seen: set[tuple] = set()
    for l in sorted(listings, key=lambda x: x.first_seen_at or datetime.min):
        l.stat_outlier = False
        l.is_duplicate = False
        if o.dedupe:
            key = _dedupe_key(l)
            if key in seen:
                l.is_duplicate = True
                continue
            seen.add(key)
        pre.append(l)

    # Stage 1 — band filter per (model, condition, market)
    by_mc: dict[tuple, list[Listing]] = defaultdict(list)
    for l in pre:
        by_mc[(l.model_key, l.condition, market_of(l))].append(l)
    stage1: list[Listing] = []
    for group in by_mc.values():
        if len(group) >= 3:
            med = median([l.price for l in group])
            for l in group:
                ratio = l.price / med
                if ratio < o.band_min_ratio or ratio > o.band_max_ratio:
                    l.stat_outlier = True
                else:
                    stage1.append(l)
        else:
            stage1.extend(group)

    # Stage 2 — MAD per (model, storage, condition, market)
    by_msc: dict[tuple, list[Listing]] = defaultdict(list)
    for l in stage1:
        by_msc[(l.model_key, l.storage_gb, l.condition, market_of(l))].append(l)
    clean: list[Listing] = []
    for group in by_msc.values():
        mask = mad_outlier_mask([l.price for l in group], o.mad_threshold, o.mad_zero_band)
        for l, keep in zip(group, mask, strict=True):
            if keep:
                clean.append(l)
            else:
                l.stat_outlier = True
    return pre, clean


def _snapshot(
    run_id: int,
    now: datetime,
    model: str,
    storage: int,
    condition: str,
    variant: str,
    raw: list[Listing],
    clean: list[Listing],
    cfg: PricingConfig,
) -> PriceSnapshot | None:
    if not clean:
        return None
    p = cfg.percentiles
    s = summarize([l.price for l in clean], p.low, p.avg, p.high)
    shop = shop_prices(s.low, s.median, s.high, condition, cfg)
    return PriceSnapshot(
        run_id=run_id,
        computed_at=now,
        model_key=model,
        storage_gb=storage,
        condition=condition,
        variant=variant,
        sample_size=s.n,
        raw_size=len(raw),
        confidence=confidence_label(s.n, cfg),
        ask_min=s.min,
        ask_low=s.low,
        ask_median=s.median,
        ask_high=s.high,
        ask_max=s.max,
        ask_mean=s.mean,
        dispersion=s.dispersion,
        sell_low=shop.sell_low,
        sell_avg=shop.sell_avg,
        sell_high=shop.sell_high,
        buy_low=shop.buy_low,
        buy_avg=shop.buy_avg,
        buy_high=shop.buy_high,
    )


def build_snapshots(
    pre: list[Listing], clean: list[Listing], run_id: int, now: datetime, cfg: PricingConfig
) -> list[PriceSnapshot]:
    variants = [v for v in cfg.variants if v in VARIANT_PREDICATES]
    pre_by_model: dict[str, list[Listing]] = defaultdict(list)
    clean_by_model: dict[str, list[Listing]] = defaultdict(list)
    for l in pre:
        pre_by_model[l.model_key].append(l)
    for l in clean:
        clean_by_model[l.model_key].append(l)

    out: list[PriceSnapshot] = []

    def add(model: str, storage: int, condition: str, variant: str, match: Callable[[Listing], bool]) -> None:
        if variant not in VARIANT_PREDICATES:
            return
        pred = VARIANT_PREDICATES[variant]
        raw = [l for l in pre_by_model[model] if match(l) and pred(l)]
        cl = [l for l in clean_by_model[model] if match(l) and pred(l)]
        snap = _snapshot(run_id, now, model, storage, condition, variant, raw, cl, cfg)
        if snap:
            out.append(snap)

    for model, items in clean_by_model.items():
        storages = sorted({l.storage_gb for l in items})
        conditions = sorted({l.condition for l in items})
        for st in storages:
            for cond in conditions:
                for v in variants:
                    add(
                        model,
                        st,
                        cond,
                        v,
                        lambda l, st=st, cond=cond: l.storage_gb == st and l.condition == cond,
                    )
            add(model, st, "all", "all", lambda l, st=st: l.storage_gb == st)
        for cond in conditions:
            add(model, 0, cond, "all", lambda l, cond=cond: l.condition == cond)
            add(model, 0, cond, "unregistered", lambda l, cond=cond: l.condition == cond)
        add(model, 0, "all", "all", lambda l: True)
    return out


def compute_snapshots(
    session: Session,
    run_id: int,
    cfg: PricingConfig,
    window_hours: int,
    now: datetime,
    ref: datetime | None = None,
) -> int:
    """``ref`` = end of the stats window (defaults to ``now``); ``now`` = timestamp stored on the snapshots."""
    cutoff = (ref or now) - timedelta(hours=window_hours)
    session.execute(
        update(Listing).where(Listing.last_seen_at >= cutoff).values(stat_outlier=False, is_duplicate=False)
    )
    listings = session.scalars(
        select(Listing).where(
            Listing.included.is_(True), Listing.last_seen_at >= cutoff, Listing.price.is_not(None)
        )
    ).all()
    pre, clean = clean_listings(listings, cfg)
    snaps = build_snapshots(pre, clean, run_id, now, cfg)
    session.add_all(snaps)
    session.flush()
    log.info(
        "pricing: %d valid listings, %d after dedupe, %d after outlier removal, %d snapshots",
        len(listings),
        len(pre),
        len(clean),
        len(snaps),
    )
    return len(snaps)
