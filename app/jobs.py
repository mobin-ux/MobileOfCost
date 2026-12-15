"""One full cycle: scrape → classify → price → cleanup → notify. Safe against overlapping runs."""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import threading
from datetime import timedelta

from sqlalchemy import delete, select

from app.catalog import get_catalog
from app.db import session_scope
from app.filters import load_filters
from app.models import Listing, PriceSnapshot, ScrapeRun, utcnow
from app.notify import notify_deals
from app.pricing.config import get_pricing_config
from app.pricing.engine import compute_snapshots
from app.scraper.pipeline import classify_all, scrape
from app.settings import get_settings

log = logging.getLogger(__name__)

_lock = threading.Lock()


def is_running() -> bool:
    return _lock.locked()


OWNER = f"{socket.gethostname()}:{os.getpid()}"


def _pid_alive(pid: int) -> bool | None:
    """None = can't tell (Windows: os.kill(pid, 0) would terminate the process)."""
    if os.name == "nt":
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def recover_interrupted_runs() -> int:
    """At startup: fail runs left «running» by an earlier process on this host (restart, crash, deploy).

    Without this, an interrupted run blocks every scheduled cycle until it goes stale (hours).
    """
    host = socket.gethostname()
    count = 0
    with session_scope() as s:
        for run in s.scalars(
            select(ScrapeRun).where(ScrapeRun.status == "running", ScrapeRun.owner.is_not(None))
        ):
            run_host, _, pid = run.owner.rpartition(":")
            if run_host != host or not pid.isdigit():
                continue
            # same pid as ours = a previous incarnation (e.g. pid 1 in a restarted container)
            if int(pid) == os.getpid() or _pid_alive(int(pid)) is False:
                run.status, run.finished_at, run.message = (
                    "failed",
                    utcnow(),
                    "interrupted (process restarted)",
                )
                count += 1
    if count:
        log.warning("marked %d interrupted run(s) as failed", count)
    return count


def mark_own_runs_interrupted() -> None:
    """At shutdown: this process's unfinished runs will never finish."""
    with session_scope() as s:
        for run in s.scalars(
            select(ScrapeRun).where(ScrapeRun.status == "running", ScrapeRun.owner == OWNER)
        ):
            run.status, run.finished_at, run.message = "failed", utcnow(), "interrupted (shutdown)"


def _another_run_active(stale_minutes: int) -> bool:
    """Cross-process guard (web + worker share the DB)."""
    with session_scope() as s:
        cutoff = utcnow() - timedelta(minutes=stale_minutes)
        running = s.scalars(select(ScrapeRun).where(ScrapeRun.status == "running")).all()
        active = False
        for run in running:
            if run.started_at >= cutoff:
                active = True
            else:
                run.status, run.finished_at, run.message = "failed", utcnow(), "abandoned (stale)"
        return active


def run_cycle(trigger: str = "scheduled", only_models: list[str] | None = None) -> int | None:
    """Run one cycle. Returns the run id, or None if another run is already in progress."""
    settings = get_settings()
    if not _lock.acquire(blocking=False):
        log.info("cycle skipped: a run is already in progress in this process")
        return None
    try:
        if _another_run_active(settings.stale_run_minutes):
            log.info("cycle skipped: another process is running a cycle")
            return None
        catalog = get_catalog()
        cfg = get_pricing_config()
        now = utcnow()
        with session_scope() as s:
            run = ScrapeRun(trigger=trigger, status="running", started_at=now, owner=OWNER)
            s.add(run)
            s.flush()
            run_id = run.id
        log.info("cycle #%d started (%s)", run_id, trigger)

        try:
            with session_scope() as s:
                filters = load_filters(s, cfg)
            # small margin so ads right at the edge still get their exact publish date checked
            crawl_cutoff = filters.cutoff(now) - timedelta(hours=6)
            stats = asyncio.run(scrape(settings, catalog, now, only_models, cutoff=crawl_cutoff))
            with session_scope() as s:
                filters = load_filters(s, cfg)  # may have been edited in the panel during the scrape
                classify_all(
                    s,
                    catalog,
                    cfg,
                    since=now - timedelta(hours=settings.stats_window_hours),
                    filters=filters,
                    now=now,
                    city_ids=settings.city_id_list,
                )
                snapshots = compute_snapshots(s, run_id, cfg, settings.stats_window_hours, now)
                included = (
                    s.query(Listing).filter(Listing.included.is_(True), Listing.last_seen_at >= now).count()
                )
                _cleanup(s, settings)
            deals = notify_deals(settings, cfg) if cfg.deals.enabled else 0
            with session_scope() as s:
                run = s.get(ScrapeRun, run_id)
                run.search_requests = stats.search_requests
                run.detail_requests = stats.detail_requests
                run.listings_seen = stats.listings_seen
                run.listings_new = stats.listings_new
                run.listings_included = included
                run.pending_details = stats.pending_details
                run.snapshots = snapshots
                run.deals = deals
                run.errors = stats.errors
                run.status = "partial" if stats.errors else "success"
                run.message = "; ".join(stats.error_messages[:5]) or None
                run.finished_at = utcnow()
            log.info(
                "cycle #%d done: seen=%d new=%d valid=%d snapshots=%d errors=%d",
                run_id,
                stats.listings_seen,
                stats.listings_new,
                included,
                snapshots,
                stats.errors,
            )
        except BaseException as exc:  # also Ctrl+C / shutdown, so a dead run never blocks the scheduler
            log.exception("cycle #%d failed", run_id)
            with session_scope() as s:
                run = s.get(ScrapeRun, run_id)
                run.status, run.finished_at, run.message = (
                    "failed",
                    utcnow(),
                    f"{type(exc).__name__}: {exc}"[:2000],
                )
            if not isinstance(exc, Exception):
                raise
        return run_id
    finally:
        _lock.release()


def recompute(trigger: str = "recompute") -> int | None:
    """Re-classify all stored listings with the current rules/filters and re-price (no scraping).

    Returns None when a scrape cycle is running — it applies the new rules itself when it finishes.
    """
    if not _lock.acquire(blocking=False):
        return None
    try:
        return _recompute(trigger)
    finally:
        _lock.release()


def _recompute(trigger: str) -> int:
    settings = get_settings()
    catalog = get_catalog()
    cfg = get_pricing_config()
    now = utcnow()
    with session_scope() as s:
        last_seen = s.scalar(select(Listing.last_seen_at).order_by(Listing.last_seen_at.desc()).limit(1))
        ref = last_seen or now
        run = ScrapeRun(trigger=trigger, status="running", started_at=now, owner=OWNER)
        s.add(run)
        s.flush()
        filters = load_filters(s, cfg)
        classify_all(s, catalog, cfg, filters=filters, now=now, city_ids=settings.city_id_list)
        run.snapshots = compute_snapshots(s, run.id, cfg, settings.stats_window_hours, now, ref=ref)
        run.listings_included = (
            s.query(Listing)
            .filter(
                Listing.included.is_(True),
                Listing.last_seen_at >= ref - timedelta(hours=settings.stats_window_hours),
            )
            .count()
        )
        run.status, run.finished_at = "success", utcnow()
        return run.id


def start_background_recompute() -> bool:
    if is_running():
        return False
    threading.Thread(target=recompute, kwargs={"trigger": "settings"}, daemon=True, name="recompute").start()
    return True


def start_background_cycle(trigger: str = "manual") -> bool:
    if is_running():
        return False
    threading.Thread(target=run_cycle, kwargs={"trigger": trigger}, daemon=True, name="scrape-cycle").start()
    return True


def _cleanup(session, settings) -> None:
    listing_cutoff = utcnow() - timedelta(days=settings.listing_retention_days)
    snap_cutoff = utcnow() - timedelta(days=settings.snapshot_retention_days)
    session.execute(delete(Listing).where(Listing.last_seen_at < listing_cutoff))
    session.execute(delete(PriceSnapshot).where(PriceSnapshot.computed_at < snap_cutoff))
