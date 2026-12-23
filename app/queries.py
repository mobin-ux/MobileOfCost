"""Read-side queries shared by the API, the calculator and notifications."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.catalog import Catalog
from app.models import Listing, PriceSnapshot, ScrapeRun
from app.scraper.classify import detect_models, is_compatible, strip_model_text
from app.textnorm import normalize

SegmentKey = tuple[str, int, str, str]  # model, storage, condition, variant


def latest_snapshot_run_id(session: Session) -> int | None:
    return session.scalar(select(func.max(PriceSnapshot.run_id)))


def snapshots_for_run(session: Session, run_id: int, **filters) -> list[PriceSnapshot]:
    q = select(PriceSnapshot).where(PriceSnapshot.run_id == run_id)
    for name, value in filters.items():
        if value is not None:
            q = q.where(getattr(PriceSnapshot, name) == value)
    return list(session.scalars(q))


def snapshot_map(snaps: list[PriceSnapshot]) -> dict[SegmentKey, PriceSnapshot]:
    return {(s.model_key, s.storage_gb, s.condition, s.variant): s for s in snaps}


def previous_run_id(session: Session, run_id: int, hours: int = 24) -> int | None:
    """The snapshot run closest to ``hours`` before ``run_id`` (for trend arrows)."""
    ts = session.scalar(select(func.max(PriceSnapshot.computed_at)).where(PriceSnapshot.run_id == run_id))
    if ts is None:
        return None
    target = ts - timedelta(hours=hours)
    rid = session.scalar(
        select(PriceSnapshot.run_id)
        .where(PriceSnapshot.computed_at <= target)
        .order_by(PriceSnapshot.computed_at.desc())
        .limit(1)
    )
    if rid is None:  # not enough history yet: compare with the oldest run we have
        rid = session.scalar(select(func.min(PriceSnapshot.run_id)).where(PriceSnapshot.run_id != run_id))
    return rid


def lookup_market(
    session: Session, model_key: str, storage_gb: int, condition: str, variant: str = "all"
) -> tuple[PriceSnapshot | None, str]:
    """Best snapshot for a calculator lookup, with graceful fallback. Returns (snapshot, source)."""
    run_id = latest_snapshot_run_id(session)
    if run_id is None:
        return None, "none"
    m = snapshot_map(snapshots_for_run(session, run_id, model_key=model_key))
    for key, source in (
        ((model_key, storage_gb, condition, variant), "exact"),
        ((model_key, storage_gb, condition, "all"), "condition"),
        ((model_key, storage_gb, "all", "all"), "storage_all_conditions"),
    ):
        snap = m.get(key)
        if snap and snap.confidence != "insufficient":
            return snap, source
    for key in ((model_key, storage_gb, condition, "all"), (model_key, storage_gb, "all", "all")):
        if key in m:
            return m[key], "low_sample"
    return None, "none"


def last_runs(session: Session, limit: int = 20) -> list[ScrapeRun]:
    return list(session.scalars(select(ScrapeRun).order_by(ScrapeRun.id.desc()).limit(limit)))


def find_deals(session: Session, window_hours: int, limit: int = 200) -> list[tuple[Listing, PriceSnapshot]]:
    """Valid, active listings priced at or below the shop's max buy price for their segment."""
    run_id = latest_snapshot_run_id(session)
    if run_id is None:
        return []
    snaps = snapshot_map(
        snapshots_for_run(session, run_id, variant="all")
        + snapshots_for_run(session, run_id, variant="unregistered")
    )
    cutoff_ts = session.scalar(
        select(func.max(PriceSnapshot.computed_at)).where(PriceSnapshot.run_id == run_id)
    )
    cutoff = cutoff_ts - timedelta(hours=window_hours)
    rows = session.scalars(
        select(Listing).where(
            Listing.included.is_(True),
            Listing.stat_outlier.is_(False),
            Listing.is_duplicate.is_(False),
            Listing.last_seen_at >= cutoff,
        )
    )
    deals: list[tuple[Listing, PriceSnapshot]] = []
    for l in rows:
        variant = "unregistered" if l.registered is False else "all"
        snap = snaps.get((l.model_key, l.storage_gb, l.condition, variant))
        if snap and snap.confidence in ("high", "medium") and l.price <= snap.buy_high:
            deals.append((l, snap))
    deals.sort(key=lambda d: d[0].price / d[1].ask_median)
    return deals[:limit]


# ───────────────────────────── phone search ─────────────────────────────

_QUERY_STORAGE = re.compile(
    r"(?<![\d.])(64|128|256|512|1024)(?!\d)\s*(?:گیگابایت|گیگ|gb|g\b)?|(?<!\d)([12])\s*(?:tb|ترابایت|ترا)"
)
_QUERY_FILLER = {
    "ایفون",
    "iphone",
    "iphon",
    "گوشی",
    "موبایل",
    "اپل",
    "apple",
    "مدل",
    "حافظه",
    "رنگ",
    "با",
    "و",
}


@dataclass
class PhoneQuery:
    model_keys: list[str] = field(default_factory=list)
    storage_gb: int | None = None
    words: list[str] = field(default_factory=list)  # everything else: colour, part number, district...
    impossible: bool = False  # names a phone we don't track (iPhone 8, ...)


def parse_phone_query(text: str, catalog: Catalog) -> PhoneQuery:
    """«۱۳ پرومکس ۲۵۶ آبی» → models [iphone-13-pro-max], storage 256, words [ابی]."""
    norm = normalize(text)
    out = PhoneQuery()
    if m := _QUERY_STORAGE.search(norm):
        out.storage_gb = int(m.group(1)) if m.group(1) else int(m.group(2)) * 1024
        norm = norm[: m.start()] + " " + norm[m.end() :]
    detections = detect_models(norm)
    out.model_keys = [m.key for m in catalog.models if any(is_compatible(d, m) for d in detections)]
    out.impossible = bool(detections) and not out.model_keys
    out.words = [w for w in strip_model_text(norm).split() if w not in _QUERY_FILLER]
    return out


def search_phones(
    session: Session,
    window_hours: int,
    query: PhoneQuery,
    *,
    storage: int | None = None,
    condition: str | None = None,
    market: str = "any",
    seller: str = "any",
    price_min: int | None = None,
    price_max: int | None = None,
    battery_min: int | None = None,
    sort: str = "deal",
) -> list[tuple[Listing, int | None]]:
    """Valid ads currently on Divar that match, each with the median price of its own segment."""
    latest = session.scalar(select(func.max(Listing.last_seen_at)))
    if latest is None or query.impossible:
        return []
    q = select(Listing).where(
        Listing.included.is_(True),
        Listing.stat_outlier.is_(False),
        Listing.is_duplicate.is_(False),
        Listing.last_seen_at >= latest - timedelta(hours=window_hours),
    )
    if query.model_keys:
        q = q.where(Listing.model_key.in_(query.model_keys))
    if storage or query.storage_gb:
        q = q.where(Listing.storage_gb == (storage or query.storage_gb))
    if condition:
        q = q.where(Listing.condition == condition)
    if market == "unregistered":
        q = q.where(Listing.registered.is_(False))
    elif market == "registered":
        q = q.where(Listing.registered.is_not(False))
    if seller != "any":
        q = q.where(Listing.is_shop.is_(seller == "shop"))
    if price_min is not None:
        q = q.where(Listing.price >= price_min)
    if price_max is not None:
        q = q.where(Listing.price <= price_max)
    if battery_min is not None:
        q = q.where(Listing.battery_health >= battery_min)

    run_id = latest_snapshot_run_id(session)
    snaps = snapshot_map(snapshots_for_run(session, run_id)) if run_id is not None else {}
    hits: list[tuple[Listing, int | None]] = []
    for l in session.scalars(q):
        if query.words:
            text = normalize(
                " ".join(filter(None, (l.title, l.color, l.district, l.part_region, l.description)))
            )
            if not all(w in text for w in query.words):
                continue
        snap = snaps.get(
            (l.model_key, l.storage_gb, l.condition, "unregistered" if l.registered is False else "all")
        )
        # a median of one or two ads is no yardstick
        hits.append((l, snap.ask_median if snap and snap.confidence != "insufficient" else None))

    def newest(l: Listing) -> float:
        return -(l.published_at or l.sort_date or l.first_seen_at).timestamp()

    keys = {
        "deal": lambda h: (h[1] is None, h[0].price / h[1] if h[1] else 0, h[0].price),
        "price": lambda h: h[0].price,
        "newest": lambda h: newest(h[0]),
        "battery": lambda h: (-(h[0].battery_health or 0), h[0].price),
    }
    return sorted(hits, key=keys[sort])
