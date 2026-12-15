"""Read-side queries shared by the API, the calculator and notifications."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Listing, PriceSnapshot, ScrapeRun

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
