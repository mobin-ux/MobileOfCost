"""Optional Telegram alerts for new buying opportunities (deals)."""

from __future__ import annotations

import logging

import httpx

from app.catalog import get_catalog
from app.db import session_scope
from app.models import utcnow
from app.pricing.config import PricingConfig
from app.queries import find_deals
from app.settings import Settings

log = logging.getLogger(__name__)

COND_FA = {"new": "نو", "like_new": "در حد نو", "used": "کارکرده"}


def _fmt(n: int) -> str:
    return f"{n:,}"


def notify_deals(settings: Settings, cfg: PricingConfig) -> int:
    """Count current deals; send the new ones to Telegram if configured. Returns number of deals."""
    catalog = get_catalog()
    enabled = bool(settings.telegram_bot_token and settings.telegram_chat_id)
    with session_scope() as session:
        deals = find_deals(session, settings.stats_window_hours, cfg.deals.max_items)
        if not enabled:
            return len(deals)
        fresh = [(l, s) for l, s in deals if l.notified_at is None]
        if not fresh:
            return len(deals)
        proxy = settings.http_proxy or None
        with httpx.Client(timeout=15, proxy=proxy) as client:
            for listing, snap in fresh[:20]:
                model = catalog.get(listing.model_key)
                discount = 1 - listing.price / snap.ask_median
                text = (
                    f"🔥 فرصت خرید: {model.name if model else listing.model_key} {listing.storage_gb}GB "
                    f"({COND_FA.get(listing.condition, '')})\n"
                    f"قیمت آگهی: {_fmt(listing.price)} تومان\n"
                    f"میانه بازار: {_fmt(snap.ask_median)} — {discount:.0%} زیر بازار\n"
                    f"حداکثر خرید مغازه: {_fmt(snap.buy_high)}\n"
                    f"{settings.divar_web_base}/v/{listing.token}"
                )
                try:
                    r = client.post(
                        f"{settings.telegram_api_base}/bot{settings.telegram_bot_token}/sendMessage",
                        json={
                            "chat_id": settings.telegram_chat_id,
                            "text": text,
                            "disable_web_page_preview": True,
                        },
                    )
                    r.raise_for_status()
                    listing.notified_at = utcnow()
                except httpx.HTTPError as exc:
                    log.warning("telegram notify failed: %s", exc)
                    break
        return len(deals)
