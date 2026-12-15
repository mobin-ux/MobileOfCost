"""Background scheduler: runs the scrape/pricing cycle every N minutes (default 120)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select

from app import jobs
from app.db import session_scope
from app.models import ScrapeRun
from app.settings import Settings

log = logging.getLogger(__name__)

JOB_ID = "scrape_cycle"
_scheduler: BackgroundScheduler | None = None


def _first_run_time(settings: Settings) -> datetime:
    """Run soon on startup unless a successful run happened recently."""
    now = datetime.now(UTC)
    interval = timedelta(minutes=settings.scrape_interval_minutes)
    with session_scope() as s:
        last = s.scalar(
            select(ScrapeRun.finished_at)
            .where(
                ScrapeRun.status.in_(("success", "partial")),
                ScrapeRun.trigger.not_in(("recompute", "settings")),
            )
            .order_by(ScrapeRun.id.desc())
            .limit(1)
        )
    if last is not None:
        due = last.replace(tzinfo=UTC) + interval
        if due > now:
            return due
    return now + timedelta(seconds=10) if settings.run_on_startup else now + interval


def start_scheduler(settings: Settings, blocking: bool = False):
    global _scheduler
    if blocking:
        from apscheduler.schedulers.blocking import BlockingScheduler

        sched = BlockingScheduler(timezone="UTC")
    else:
        sched = BackgroundScheduler(timezone="UTC")
    first = _first_run_time(settings)
    sched.add_job(
        jobs.run_cycle,
        IntervalTrigger(minutes=settings.scrape_interval_minutes),
        kwargs={"trigger": "scheduled"},
        id=JOB_ID,
        next_run_time=first,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=900,
        replace_existing=True,
    )
    _scheduler = sched
    log.info("scheduler: every %d min, first run at %s UTC", settings.scrape_interval_minutes, first)
    sched.start()
    return sched


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
    _scheduler = None


def next_run_time() -> datetime | None:
    if _scheduler is None:
        return None
    job = _scheduler.get_job(JOB_ID)
    return job.next_run_time if job else None
