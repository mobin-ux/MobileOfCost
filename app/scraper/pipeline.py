"""Scrape pipeline: search every tracked model on Divar, fetch details of new ads, classify."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog import Catalog, PhoneModel
from app.db import session_scope
from app.filters import AdFilters
from app.models import Listing, PriceObservation
from app.pricing.config import PricingConfig
from app.scraper.classify import RawListing, classify
from app.scraper.client import DivarClient, DivarError, PostGone
from app.scraper.extract import SearchItem, parse_post_detail, parse_search_page
from app.settings import Settings
from app.textnorm import parse_price

log = logging.getLogger(__name__)


@dataclass
class ScrapeStats:
    search_requests: int = 0
    detail_requests: int = 0
    listings_seen: int = 0
    listings_new: int = 0
    pending_details: int = 0
    errors: int = 0
    error_messages: list[str] = field(default_factory=list)


async def crawl_model(
    client: DivarClient, city_id: str, model: PhoneModel, max_pages: int, cutoff: datetime | None = None
) -> tuple[PhoneModel, str, list[SearchItem], int]:
    """Page through a model's newest ads. With ``cutoff``, skip older ads and stop as soon as a whole
    page is older (Divar lists newest first), which keeps each run short."""
    items: dict[str, SearchItem] = {}
    pagination: dict | None = None
    requests = 0
    for _ in range(max_pages):
        data = await client.search(city_id, model.divar_slug or "", pagination)
        requests += 1
        page = parse_search_page(data)
        fresh = [it for it in page.items if cutoff is None or it.sort_date is None or it.sort_date >= cutoff]
        for it in fresh:
            items.setdefault(it.token, it)
        if not page.items or not page.next_pagination or (cutoff is not None and not fresh):
            break
        pagination = page.next_pagination
    return model, city_id, list(items.values()), requests


def upsert_search_items(
    session: Session, model: PhoneModel, city_id: str, items: list[SearchItem], now: datetime
) -> int:
    if not items:
        return 0
    tokens = [i.token for i in items]
    existing = {l.token: l for l in session.scalars(select(Listing).where(Listing.token.in_(tokens)))}
    new = 0
    for it in items:
        price = parse_price(it.price_text)
        listing = existing.get(it.token)
        if listing is None:
            listing = Listing(
                token=it.token,
                city_id=city_id,
                model_key=model.key,
                first_seen_at=now,
                exclude_reason="pending_detail",
                included=False,
            )
            session.add(listing)
            new += 1
            session.add(PriceObservation(token=it.token, price=price, observed_at=now))
            listing.price = price
        elif listing.price != price and price is not None:
            session.add(PriceObservation(token=it.token, price=price, observed_at=now))
            listing.price = price
            listing.price_changed_at = now
        listing.model_key = model.key
        listing.title = it.title[:300]
        listing.price_text = it.price_text
        listing.search_condition = it.condition_text
        listing.red_text = it.red_text
        listing.district = it.district
        listing.image_url = it.image_url
        listing.is_shop = it.is_shop
        listing.is_promoted = it.is_promoted
        listing.sort_date = it.sort_date or listing.sort_date
        listing.last_seen_at = now
        listing.removed = False
    return new


async def fetch_details(client: DivarClient, tokens: list[str], now: datetime, stats: ScrapeStats) -> None:
    async def one(token: str):
        try:
            return token, await client.post_detail(token)
        except PostGone:
            return token, None
        except DivarError as exc:
            return token, exc

    batch = max(8, client.settings.concurrency * 6)
    for i in range(0, len(tokens), batch):
        chunk = tokens[i : i + batch]
        results = await asyncio.gather(*(one(t) for t in chunk))
        stats.detail_requests += len(chunk)
        with session_scope() as session:
            rows = {l.token: l for l in session.scalars(select(Listing).where(Listing.token.in_(chunk)))}
            for token, payload in results:
                listing = rows.get(token)
                if listing is None:
                    continue
                if isinstance(payload, Exception):
                    stats.errors += 1
                    continue
                listing.detail_fetched_at = now
                if payload is None:
                    listing.removed = True
                    continue
                detail = parse_post_detail(token, payload)
                listing.description = detail.description[:5000] if detail.description else None
                listing.attrs = detail.attrs
                listing.published_at = detail.published_at
                listing.ad_city_id = detail.city_id
                if detail.title:
                    listing.title = detail.title[:300]
        log.info("details: %d/%d fetched", min(i + batch, len(tokens)), len(tokens))


def classify_listing(
    listing: Listing,
    catalog: Catalog,
    cfg: PricingConfig,
    filters: AdFilters | None = None,
    now: datetime | None = None,
    city_ids: list[str] | None = None,
) -> None:
    model = catalog.get(listing.model_key)
    if model is None:
        listing.included, listing.exclude_reason = False, "unknown_model"
        return
    if listing.removed:
        listing.included, listing.exclude_reason = False, "removed"
        return
    if listing.detail_fetched_at is None:
        listing.included, listing.exclude_reason = False, "pending_detail"
        return
    raw = RawListing(
        title=listing.title,
        description=listing.description,
        attrs=listing.attrs,
        price_text=listing.price_text,
        search_condition=listing.search_condition,
        is_shop=listing.is_shop,
    )
    c = classify(raw, model, catalog, cfg)
    for name in (
        "price",
        "storage_gb",
        "ram_gb",
        "color",
        "condition",
        "sim_count",
        "is_original",
        "part_region",
        "registered",
        "not_active",
        "battery_health",
        "battery_cycles",
        "body_status",
        "screen_status",
        "camera_status",
        "has_box",
        "has_warranty",
        "installment",
        "exchange",
        "flags",
        "included",
        "exclude_reason",
    ):
        setattr(listing, name, getattr(c, name))
    scope = scope_reason(listing, filters, now, city_ids)
    if scope:
        listing.included, listing.exclude_reason = False, scope


def ad_date(listing: Listing) -> datetime | None:
    return listing.published_at or listing.sort_date


def scope_reason(
    listing: Listing, filters: AdFilters | None, now: datetime | None, city_ids: list[str] | None
) -> str | None:
    """Scope set by the shop owner: city, ad age, price range. Checked before quality rules."""
    if city_ids and listing.ad_city_id and listing.ad_city_id not in city_ids:
        return "other_city"
    if filters is None:
        return None
    published = ad_date(listing)
    if now is not None and published is not None and published < filters.cutoff(now):
        return "too_old"
    if listing.price is not None and not filters.range_for(listing.model_key).contains(listing.price):
        return "price_out_of_range"
    return None


def classify_all(
    session: Session,
    catalog: Catalog,
    cfg: PricingConfig,
    since: datetime | None = None,
    filters: AdFilters | None = None,
    now: datetime | None = None,
    city_ids: list[str] | None = None,
) -> int:
    q = select(Listing)
    if since is not None:
        q = q.where(Listing.last_seen_at >= since)
    count = 0
    for listing in session.scalars(q):
        classify_listing(listing, catalog, cfg, filters, now, city_ids)
        count += 1
    session.flush()
    return count


async def scrape(
    settings: Settings,
    catalog: Catalog,
    now: datetime,
    only_models: list[str] | None = None,
    transport=None,
    cutoff: datetime | None = None,
) -> ScrapeStats:
    """``cutoff``: ignore ads listed before this time (UTC) — see AdFilters.max_age_days."""
    stats = ScrapeStats()
    models = [m for m in catalog.tracked() if not only_models or m.key in only_models]
    async with DivarClient(settings, transport=transport) as client:
        # ── phase 1: search result pages ──
        tasks = [
            crawl_model(client, city, m, settings.max_pages_per_model, cutoff)
            for city in settings.city_id_list
            for m in models
        ]
        pairs = [(city, m) for city in settings.city_id_list for m in models]
        results = list(await asyncio.gather(*tasks, return_exceptions=True))
        # second pass for transient failures (network blips, throttling), one model at a time
        failed = [i for i, r in enumerate(results) if isinstance(r, BaseException)]
        if failed:
            log.warning("search: retrying %d failed models", len(failed))
            await asyncio.sleep(15)
            for i in failed:
                city, m = pairs[i]
                try:
                    results[i] = await crawl_model(client, city, m, settings.max_pages_per_model, cutoff)
                except Exception as exc:  # noqa: BLE001
                    results[i] = exc
        with session_scope() as session:
            for (city, m), res in zip(pairs, results, strict=True):
                if isinstance(res, BaseException):
                    stats.errors += 1
                    stats.error_messages.append(f"{m.key}: {str(res)[:160]}")
                    log.error("search failed for %s: %s", m.key, res)
                    continue
                model, city, items, requests = res
                stats.search_requests += requests
                stats.listings_seen += len(items)
                stats.listings_new += upsert_search_items(session, model, city, items, now)
                log.info("search %-22s city=%s ads=%d pages=%d", model.key, city, len(items), requests)

        # ── phase 2: details of new ads ──
        with session_scope() as session:
            pending = session.scalars(
                select(Listing.token)
                .where(Listing.detail_fetched_at.is_(None), Listing.last_seen_at == now)
                .order_by(Listing.first_seen_at.desc())
            ).all()
        to_fetch = list(pending[: settings.max_detail_fetch_per_run])
        stats.pending_details = max(0, len(pending) - len(to_fetch))
        log.info(
            "details: %d new ads to fetch (%d deferred to next run)", len(to_fetch), stats.pending_details
        )
        await fetch_details(client, to_fetch, now, stats)
    return stats
