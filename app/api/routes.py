"""JSON API (documented at /docs)."""

from __future__ import annotations

import csv
import io
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import __version__, jobs, labels, queries
from app.calculator.engine import EvaluateRequest, EvaluateResult, evaluate, get_calculator_config
from app.catalog import get_catalog
from app.db import get_db
from app.filters import SETTINGS_KEY, AdFilters, default_filters, load_filters, save_filters
from app.models import AppSetting, Listing, PriceSnapshot, ScrapeRun, utcnow
from app.pricing.config import get_pricing_config
from app.scheduler import next_run_time
from app.settings import get_settings

router = APIRouter(prefix="/api")


def _iso(dt) -> str | None:
    return dt.isoformat() + "Z" if dt else None


def snapshot_dict(s: PriceSnapshot) -> dict:
    return {
        "model_key": s.model_key,
        "storage_gb": s.storage_gb,
        "condition": s.condition,
        "variant": s.variant,
        "sample_size": s.sample_size,
        "raw_size": s.raw_size,
        "confidence": s.confidence,
        "ask": {
            "min": s.ask_min,
            "low": s.ask_low,
            "median": s.ask_median,
            "high": s.ask_high,
            "max": s.ask_max,
            "mean": s.ask_mean,
        },
        "dispersion": s.dispersion,
        "sell": {"low": s.sell_low, "avg": s.sell_avg, "high": s.sell_high},
        "buy": {"low": s.buy_low, "avg": s.buy_avg, "high": s.buy_high},
        "computed_at": _iso(s.computed_at),
    }


def listing_dict(l: Listing) -> dict:
    web = get_settings().divar_web_base
    return {
        "token": l.token,
        "url": f"{web}/v/{l.token}",
        "model_key": l.model_key,
        "title": l.title,
        "price": l.price,
        "storage_gb": l.storage_gb,
        "condition": l.condition,
        "color": l.color,
        "battery_health": l.battery_health,
        "battery_cycles": l.battery_cycles,
        "part_region": l.part_region,
        "registered": l.registered,
        "sim_count": l.sim_count,
        "is_shop": l.is_shop,
        "district": l.district,
        "image_url": l.image_url,
        "flags": l.flags or [],
        "included": l.included,
        "exclude_reason": l.exclude_reason,
        "stat_outlier": l.stat_outlier,
        "is_duplicate": l.is_duplicate,
        "published_at": _iso(l.published_at or l.sort_date),
        "first_seen_at": _iso(l.first_seen_at),
        "last_seen_at": _iso(l.last_seen_at),
    }


def run_dict(r: ScrapeRun) -> dict:
    return {
        "id": r.id,
        "trigger": r.trigger,
        "status": r.status,
        "started_at": _iso(r.started_at),
        "finished_at": _iso(r.finished_at),
        "duration_sec": int((r.finished_at - r.started_at).total_seconds()) if r.finished_at else None,
        "search_requests": r.search_requests,
        "detail_requests": r.detail_requests,
        "listings_seen": r.listings_seen,
        "listings_new": r.listings_new,
        "listings_included": r.listings_included,
        "pending_details": r.pending_details,
        "snapshots": r.snapshots,
        "deals": r.deals,
        "errors": r.errors,
        "message": r.message,
    }


# ───────────────────────────── meta ─────────────────────────────


@router.get("/health", tags=["meta"])
def health(db: Session = Depends(get_db)):
    last = db.scalar(select(ScrapeRun).order_by(ScrapeRun.id.desc()).limit(1))
    return {
        "status": "ok",
        "version": __version__,
        "time": _iso(utcnow()),
        "running": jobs.is_running(),
        "next_run": next_run_time().isoformat() if next_run_time() else None,
        "last_run": run_dict(last) if last else None,
    }


@router.get("/meta", tags=["meta"])
def meta(db: Session = Depends(get_db)):
    settings = get_settings()
    return {
        "labels": labels.all_labels(),
        "interval_minutes": settings.scrape_interval_minutes,
        "cities": settings.city_id_list,
        "city_names": [labels.CITIES.get(c, c) for c in settings.city_id_list],
        "filters": load_filters(db, get_pricing_config()).model_dump(),
        "variants": get_pricing_config().variants,
    }


@router.get("/catalog", tags=["meta"])
def catalog():
    return [m.to_dict() for m in get_catalog().models]


# ───────────────────────────── prices ─────────────────────────────


@router.get("/prices", tags=["prices"])
def prices(
    condition: str | None = Query(None, description="new | like_new | used | all"),
    variant: str = Query("all"),
    model: str | None = None,
    db: Session = Depends(get_db),
):
    run_id = queries.latest_snapshot_run_id(db)
    if run_id is None:
        return {"run_id": None, "computed_at": None, "items": []}
    items = queries.snapshots_for_run(db, run_id, condition=condition, variant=variant, model_key=model)
    prev_id = queries.previous_run_id(db, run_id)
    prev = queries.snapshot_map(queries.snapshots_for_run(db, prev_id, variant=variant)) if prev_id else {}
    out = []
    for s in items:
        d = snapshot_dict(s)
        p = prev.get((s.model_key, s.storage_gb, s.condition, s.variant))
        d["change"] = round(s.ask_median / p.ask_median - 1, 4) if p and p.ask_median else None
        out.append(d)
    computed = max((s.computed_at for s in items), default=None)
    return {"run_id": run_id, "computed_at": _iso(computed), "items": out}


@router.get("/prices/history", tags=["prices"])
def price_history(
    model: str,
    storage: int = 0,
    condition: str = "all",
    variant: str = "all",
    days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_db),
):
    since = utcnow() - timedelta(days=days)
    rows = db.scalars(
        select(PriceSnapshot)
        .where(
            PriceSnapshot.model_key == model,
            PriceSnapshot.storage_gb == storage,
            PriceSnapshot.condition == condition,
            PriceSnapshot.variant == variant,
            PriceSnapshot.computed_at >= since,
        )
        .order_by(PriceSnapshot.computed_at)
    ).all()
    return [snapshot_dict(s) for s in rows]


@router.get("/export/prices.csv", tags=["prices"])
def export_csv(variant: str = "all", db: Session = Depends(get_db)):
    run_id = queries.latest_snapshot_run_id(db)
    cat = get_catalog()
    buf = io.StringIO()
    buf.write("﻿")  # BOM so Excel opens Persian text correctly
    w = csv.writer(buf)
    w.writerow(
        [
            "مدل",
            "حافظه (GB)",
            "وضعیت",
            "نسخه",
            "تعداد نمونه",
            "اطمینان",
            "فروش - کمترین",
            "فروش - متوسط",
            "فروش - دست بالا",
            "خرید - کمترین",
            "خرید - متوسط",
            "خرید - دست بالا",
            "زمان محاسبه",
        ]
    )
    if run_id is not None:
        snaps = queries.snapshots_for_run(db, run_id, variant=variant)
        order = {m.key: m.order for m in cat.models}
        snaps.sort(key=lambda s: (order.get(s.model_key, 999), s.storage_gb, s.condition))
        for s in snaps:
            m = cat.get(s.model_key)
            w.writerow(
                [
                    m.name if m else s.model_key,
                    s.storage_gb or "همه",
                    labels.CONDITIONS.get(s.condition, s.condition),
                    labels.VARIANTS.get(s.variant, s.variant),
                    s.sample_size,
                    labels.CONFIDENCE.get(s.confidence),
                    s.sell_low,
                    s.sell_avg,
                    s.sell_high,
                    s.buy_low,
                    s.buy_avg,
                    s.buy_high,
                    _iso(s.computed_at),
                ]
            )
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="iphone-prices.csv"'},
    )


# ───────────────────────────── listings ─────────────────────────────


@router.get("/listings", tags=["listings"])
def listings(
    model: str | None = None,
    storage: int | None = None,
    condition: str | None = None,
    status: Literal["valid", "excluded", "outlier", "all"] = "valid",
    market: Literal["registered", "unregistered", "any"] = "any",
    active_only: bool = True,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    q = select(Listing)
    if model:
        q = q.where(Listing.model_key == model)
    if storage:
        q = q.where(Listing.storage_gb == storage)
    if condition and condition != "all":
        q = q.where(Listing.condition == condition)
    if market == "unregistered":
        q = q.where(Listing.registered.is_(False))
    elif market == "registered":
        q = q.where((Listing.registered.is_(None)) | (Listing.registered.is_(True)))
    if active_only:
        latest = db.scalar(select(func.max(Listing.last_seen_at)))
        if latest:
            q = q.where(Listing.last_seen_at >= latest - timedelta(hours=get_settings().stats_window_hours))
    if status == "valid":
        q = q.where(
            Listing.included.is_(True), Listing.stat_outlier.is_(False), Listing.is_duplicate.is_(False)
        )
    elif status == "outlier":
        q = q.where(
            Listing.included.is_(True), (Listing.stat_outlier.is_(True)) | (Listing.is_duplicate.is_(True))
        )
    elif status == "excluded":
        q = q.where(Listing.included.is_(False))
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.scalars(q.order_by(Listing.price.asc().nulls_last()).limit(limit).offset(offset)).all()
    return {"total": total, "items": [listing_dict(l) for l in rows]}


@router.get("/search", tags=["listings"])
def search_phones(
    q: str = Query("", max_length=120, description="free text, e.g. «۱۳ پرومکس ۲۵۶ آبی»"),
    storage: int | None = None,
    condition: Literal["new", "like_new", "used"] | None = None,
    market: Literal["registered", "unregistered", "any"] = "any",
    seller: Literal["individual", "shop", "any"] = "any",
    price_min: int | None = Query(None, ge=0),
    price_max: int | None = Query(None, ge=0),
    battery_min: int | None = Query(None, ge=0, le=100),
    sort: Literal["deal", "price", "newest", "battery"] = "deal",
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """Search the phones on sale right now; every hit is compared with its own market's median price."""
    parsed = queries.parse_phone_query(q, get_catalog())
    hits = queries.search_phones(
        db,
        get_settings().stats_window_hours,
        parsed,
        storage=storage,
        condition=condition,
        market=market,
        seller=seller,
        price_min=price_min,
        price_max=price_max,
        battery_min=battery_min,
        sort=sort,
    )
    return {
        "total": len(hits),
        "understood": {"models": parsed.model_keys, "storage_gb": parsed.storage_gb, "words": parsed.words},
        "items": [
            listing_dict(l)
            | {"market_median": median, "diff": round(l.price / median - 1, 4) if median else None}
            for l, median in hits[:limit]
        ],
    }


@router.get("/listings/summary", tags=["listings"])
def listings_summary(db: Session = Depends(get_db)):
    latest = db.scalar(select(func.max(Listing.last_seen_at)))
    if not latest:
        return {"active": 0, "valid": 0, "reasons": {}}
    cutoff = latest - timedelta(hours=get_settings().stats_window_hours)
    rows = db.execute(
        select(Listing.exclude_reason, func.count())
        .where(Listing.last_seen_at >= cutoff)
        .group_by(Listing.exclude_reason)
    ).all()
    reasons = {r or "valid": c for r, c in rows}
    outliers = db.scalar(
        select(func.count()).where(
            Listing.last_seen_at >= cutoff,
            Listing.included.is_(True),
            (Listing.stat_outlier.is_(True)) | (Listing.is_duplicate.is_(True)),
        )
    )
    return {
        "active": sum(reasons.values()),
        "valid": reasons.pop("valid", 0),
        "outliers": outliers,
        "reasons": reasons,
    }


@router.get("/deals", tags=["listings"])
def deals(limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)):
    out = []
    for l, s in queries.find_deals(db, get_settings().stats_window_hours, limit):
        d = listing_dict(l)
        d["market_median"] = s.ask_median
        d["buy_high"] = s.buy_high
        d["sell_avg"] = s.sell_avg
        d["discount"] = round(1 - l.price / s.ask_median, 4)
        d["potential_profit"] = s.sell_avg - l.price
        out.append(d)
    return out


# ───────────────────────────── runs ─────────────────────────────


@router.get("/runs", tags=["runs"])
def runs(limit: int = Query(30, ge=1, le=200), db: Session = Depends(get_db)):
    return [run_dict(r) for r in queries.last_runs(db, limit)]


@router.post("/runs", tags=["runs"], status_code=202)
def trigger_run(db: Session = Depends(get_db)):
    """Start a scrape now. Open to everyone (no token); limited to one run at a time and a cooldown."""
    settings = get_settings()
    if jobs.is_running() or db.scalar(select(ScrapeRun.id).where(ScrapeRun.status == "running").limit(1)):
        raise HTTPException(409, "یک بروزرسانی در حال اجراست")
    last = db.scalar(
        select(ScrapeRun.started_at)
        .where(
            ScrapeRun.status.in_(("success", "partial")),
            ScrapeRun.trigger.not_in(("recompute", "settings")),
        )
        .order_by(ScrapeRun.id.desc())
        .limit(1)
    )
    if last is not None:
        wait = last + timedelta(minutes=settings.manual_run_cooldown_minutes) - utcnow()
        if wait.total_seconds() > 0:
            minutes = max(1, round(wait.total_seconds() / 60))
            raise HTTPException(
                429,
                f"قیمت‌ها به‌تازگی بروزرسانی شده‌اند؛ {minutes} دقیقه دیگر دوباره امتحان کنید. "
                f"(بروزرسانی خودکار هر {settings.scrape_interval_minutes // 60} ساعت انجام می‌شود)",
            )
    if not jobs.start_background_cycle(trigger="manual"):
        raise HTTPException(409, "یک بروزرسانی در حال اجراست")
    return {"started": True}


# ───────────────────────────── settings ─────────────────────────────


@router.get("/settings/filters", tags=["settings"])
def get_filters(db: Session = Depends(get_db)):
    """Ad scope: max ad age (days) and price ranges — global and per model (toman)."""
    cfg = get_pricing_config()
    row = db.get(AppSetting, SETTINGS_KEY)
    return {
        "filters": load_filters(db, cfg).model_dump(),
        "defaults": default_filters(cfg).model_dump(),
        "updated_at": _iso(row.updated_at) if row else None,
    }


@router.put("/settings/filters", tags=["settings"])
def put_filters(body: AdFilters, db: Session = Depends(get_db)):
    catalog = get_catalog()
    unknown = [k for k in body.model_prices if catalog.get(k) is None]
    if unknown:
        raise HTTPException(422, f"مدل نامعتبر: {', '.join(unknown)}")
    saved = save_filters(db, body)
    db.commit()
    # re-price now with the new scope; if a scrape is running it applies the new filters when it ends
    recomputing = jobs.start_background_recompute()
    return {"filters": saved.model_dump(), "recomputing": recomputing}


# ───────────────────────────── calculator ─────────────────────────────


@router.get("/calculator/config", tags=["calculator"])
def calculator_config():
    return get_calculator_config()


@router.post("/calculator/evaluate", tags=["calculator"], response_model=EvaluateResult)
def calculator_evaluate(req: EvaluateRequest, db: Session = Depends(get_db)):
    try:
        return evaluate(req, db, get_catalog(), get_pricing_config(), get_calculator_config())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
