"""End-to-end: mocked Divar API → scrape → classify → price snapshots."""

import asyncio
import json
from datetime import datetime

import httpx

from app.models import Listing, PriceSnapshot, ScrapeRun
from app.pricing.engine import compute_snapshots
from app.scraper.client import RateLimiter
from app.scraper.pipeline import classify_all, scrape
from app.settings import Settings

NOW = datetime(2026, 12, 15, 12, 0, 0)

ADS = {
    # token: (title, price, attrs)
    "a1": ("آیفون ۱۵ پرومکس ۲۵۶ zaa", 300, {"سلامت باتری": "۹۰ درصد"}),
    "a2": ("iphone 15 pro max 256", 305, {}),
    "a3": ("15 pro max رجیستر شده", 310, {}),
    "a4": ("آیفون ۱۵ پرو مکس", 295, {}),
    "a5": ("۱۵ پرومکس تمیز", 315, {}),
    "a6": ("ایفون ۱۵ پرومکس", 30, {}),  # fake/down-payment price → outlier
    "a7": ("۱۵ پرومکس اقساطی", 250, {}),  # installment → excluded
    "gone": ("deleted ad", 300, {}),
}


def handler(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/search"):
        body = json.loads(request.content)
        slug = body["search_data"]["form_data"]["data"]["brand_model"]["repeated_string"]["value"][0]
        if slug != "apple iphone 15 pro max":
            return httpx.Response(200, json={"list_widgets": [], "pagination": {"has_next_page": False}})
        rows = [
            {
                "widget_type": "POST_ROW",
                "data": {
                    "token": t,
                    "title": title,
                    "middle_description_text": f"{price},000,000 تومان",
                    "top_description_text": "در حد نو",
                },
            }
            for t, (title, price, _) in ADS.items()
        ]
        return httpx.Response(200, json={"list_widgets": rows, "pagination": {"has_next_page": False}})
    token = request.url.path.rsplit("/", 1)[-1]
    if token == "gone":
        return httpx.Response(404)
    title, price, extra = ADS[token]
    attrs = {"وضعیت": "در حد نو", "حافظهٔ داخلی": "۲۵۶ گیگابایت", "اصالت برند": "اصل", **extra}
    widgets = [
        {"widget_type": "UNEXPANDABLE_ROW", "data": {"title": k, "value": v}} for k, v in attrs.items()
    ]
    widgets.append({"widget_type": "DESCRIPTION_ROW", "data": {"text": "بدون خط و خش"}})
    return httpx.Response(200, json={"sections": [{"widgets": widgets}]})


def test_scrape_classify_price(db, catalog, pcfg, monkeypatch):
    from app import db as dbmod

    settings = Settings(requests_per_second=0, max_pages_per_model=2, city_ids="1")
    stats = asyncio.run(
        scrape(
            settings, catalog, NOW, only_models=["iphone-15-pro-max"], transport=httpx.MockTransport(handler)
        )
    )
    assert stats.listings_seen == len(ADS)
    assert stats.listings_new == len(ADS)
    assert stats.errors == 0

    with dbmod.session_scope() as s:
        classify_all(s, catalog, pcfg)
        run = ScrapeRun(status="running", started_at=NOW)
        s.add(run)
        s.flush()
        compute_snapshots(s, run.id, pcfg, 8, NOW)

    with dbmod.session_scope() as s:
        by = {l.token: l for l in s.query(Listing)}
        assert by["a7"].exclude_reason == "installment"
        assert by["gone"].exclude_reason == "removed"
        assert by["a1"].battery_health == 90 and by["a1"].part_region == "ZA"
        assert by["a6"].stat_outlier
        snap = s.query(PriceSnapshot).filter_by(storage_gb=256, condition="like_new", variant="all").one()
        assert snap.sample_size == 5
        assert snap.ask_median == 305_000_000


def test_rate_limiter_backs_off_and_recovers():
    rl = RateLimiter(2.0)
    rl.penalize()
    assert rl.rate < 2.0
    for _ in range(RateLimiter.REWARD_STREAK * 10):
        rl.reward()
    assert rl.rate == 2.0


def test_interrupted_runs_are_recovered(db, monkeypatch):
    import os
    import socket

    from app import db as dbmod
    from app import jobs

    host = socket.gethostname()
    with dbmod.session_scope() as s:
        s.add_all(
            [
                ScrapeRun(
                    status="running", started_at=NOW, owner=f"{host}:{os.getpid()}"
                ),  # previous incarnation
                ScrapeRun(
                    status="running", started_at=NOW, owner="other-host:1"
                ),  # another machine: leave it
                ScrapeRun(status="running", started_at=NOW, owner=None),  # legacy row: stale rule handles it
            ]
        )
    assert jobs.recover_interrupted_runs() == 1
    with dbmod.session_scope() as s:
        statuses = [r.status for r in s.query(ScrapeRun).order_by(ScrapeRun.id)]
    assert statuses == ["failed", "running", "running"]

    with dbmod.session_scope() as s:
        s.add(ScrapeRun(status="running", started_at=NOW, owner=jobs.OWNER))
    jobs.mark_own_runs_interrupted()
    with dbmod.session_scope() as s:
        last = s.query(ScrapeRun).order_by(ScrapeRun.id.desc()).first()
        assert last.status == "failed" and last.message == "interrupted (shutdown)"
