"""FastAPI application: web panel + JSON API + in-process scheduler."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from app import __version__, jobs
from app.api import pages, routes
from app.db import init_db
from app.logging_setup import setup_logging
from app.scheduler import start_scheduler, stop_scheduler
from app.settings import get_settings

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    init_db()
    jobs.recover_interrupted_runs()
    if settings.is_production and not settings.admin_token:
        log.warning("POM_ADMIN_TOKEN is not set: the manual-refresh endpoint is unprotected!")
    if settings.scheduler_enabled:
        start_scheduler(settings)
    yield
    stop_scheduler()
    jobs.mark_own_runs_interrupted()


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level)
    app = FastAPI(
        title="PriceOfMobile API",
        description="پایش قیمت آیفون در دیوار، قیمت‌گذاری سه‌سطحی خرید/فروش و ماشین‌حساب خرید",
        version=__version__,
        lifespan=lifespan,
    )
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.mount("/static", StaticFiles(directory=pages.WEB_DIR / "static"), name="static")
    app.include_router(routes.router)
    app.include_router(pages.router)
    return app


app = create_app()
