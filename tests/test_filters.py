"""Isfahan scope, Jalali publish dates, ad-age window and price-range settings."""

import asyncio
from datetime import datetime, timedelta

import httpx
import pytest

from app.filters import AdFilters, PriceRange, load_filters, save_filters
from app.jalali import jalali_to_gregorian, parse_published
from app.models import Listing
from app.scraper.client import DivarClient
from app.scraper.extract import parse_post_detail, parse_search_page
from app.scraper.pipeline import crawl_model, scope_reason
from app.settings import Settings

NOW = datetime(2026, 12, 15, 12, 0, 0)


def test_jalali_conversion():
    assert jalali_to_gregorian(1405, 9, 24) == (2026, 12, 15)
    assert jalali_to_gregorian(1403, 1, 1) == (2024, 3, 20)
    assert jalali_to_gregorian(1402, 12, 29) == (2024, 3, 19)
    # Tehran 13:57 == 10:27 UTC
    meta = "انتشار آگهی: ۲۴ آذر ۱۴۰۵، ۱۳:۵۷\nآخرین به‌روز‌رسانی: ۲۵ آذر ۱۴۰۵، ۰۹:۰۰"
    assert parse_published(meta) == datetime(2026, 12, 15, 10, 27)
    assert parse_published("بدون تاریخ") is None


def test_extract_dates_and_city():
    page = parse_search_page(
        {
            "list_widgets": [
                {
                    "widget_type": "POST_ROW",
                    "data": {
                        "token": "t1",
                        "title": "آیفون ۱۳",
                        "middle_description_text": "۱۰۰٬۰۰۰٬۰۰۰ تومان",
                    },
                    "action_log": {"server_side_info": {"info": {"sort_date": "2026-12-15T10:27:35.19Z"}}},
                }
            ]
        }
    )
    assert page.items[0].sort_date == datetime(2026, 12, 15, 10, 27, 35, 190000)
    detail = parse_post_detail(
        "t1",
        {
            "city": {"city_id": "4", "name": "اصفهان"},
            "sections": [
                {
                    "widgets": [
                        {
                            "widget_type": "DESCRIPTION_ROW",
                            "data": {"text": "انتشار آگهی: ۲۴ آذر ۱۴۰۵، ۱۳:۵۷", "small": True},
                        }
                    ]
                }
            ],
        },
    )
    assert detail.city_id == "4"
    assert detail.published_at == datetime(2026, 12, 15, 10, 27)
    assert not detail.description  # the small meta row is not the ad text


def _row(token, when):
    return {
        "widget_type": "POST_ROW",
        "data": {"token": token, "title": "iphone", "middle_description_text": "۱۰۰٬۰۰۰٬۰۰۰ تومان"},
        "action_log": {"server_side_info": {"info": {"sort_date": when.isoformat() + "Z"}}},
    }


def test_crawl_stops_at_old_ads(catalog):
    fresh, old = NOW - timedelta(hours=5), NOW - timedelta(days=10)
    pages = [
        {
            "list_widgets": [_row("n1", fresh), _row("n2", fresh), _row("o1", old)],
            "pagination": {"has_next_page": True, "data": {"p": 2}},
        },
        {
            "list_widgets": [_row("o2", old), _row("o3", old)],
            "pagination": {"has_next_page": True, "data": {"p": 3}},
        },
        {"list_widgets": [_row("n9", fresh)], "pagination": {"has_next_page": False}},
    ]
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=pages[len(calls) - 1])

    async def go():
        async with DivarClient(
            Settings(requests_per_second=0), transport=httpx.MockTransport(handler)
        ) as client:
            return await crawl_model(client, "4", catalog.get("iphone-13"), 8, cutoff=NOW - timedelta(days=3))

    _, city, items, requests = asyncio.run(go())
    assert city == "4"
    assert [i.token for i in items] == ["n1", "n2"]
    assert requests == 2  # page 2 was entirely old → stopped, page 3 never requested


def test_scope_reason():
    f = AdFilters(
        max_age_days=3,
        price=PriceRange(min=10_000_000, max=500_000_000),
        model_prices={"iphone-x": PriceRange(min=30_000_000, max=90_000_000)},
    )
    base = dict(
        model_key="iphone-13", price=100_000_000, ad_city_id="4", published_at=NOW - timedelta(days=1)
    )
    assert scope_reason(Listing(**base), f, NOW, ["4"]) is None
    assert scope_reason(Listing(**{**base, "ad_city_id": "1"}), f, NOW, ["4"]) == "other_city"
    assert (
        scope_reason(Listing(**{**base, "published_at": NOW - timedelta(days=4)}), f, NOW, ["4"]) == "too_old"
    )
    # falls back to Divar's list sort date when the publish date is unknown
    l = Listing(**{**base, "published_at": None, "sort_date": NOW - timedelta(days=5)})
    assert scope_reason(l, f, NOW, ["4"]) == "too_old"
    assert scope_reason(Listing(**{**base, "price": 5_000_000}), f, NOW, ["4"]) == "price_out_of_range"
    # per-model range overrides the global one
    assert (
        scope_reason(Listing(**{**base, "model_key": "iphone-x", "price": 100_000_000}), f, NOW, ["4"])
        == "price_out_of_range"
    )
    assert (
        scope_reason(Listing(**{**base, "model_key": "iphone-x", "price": 60_000_000}), f, NOW, ["4"]) is None
    )


def test_price_range_validation():
    with pytest.raises(ValueError):
        PriceRange(min=10, max=5)


def test_filters_persist(db, pcfg):
    assert load_filters(db, pcfg).max_age_days == 3  # default from pricing.yaml
    save_filters(
        db, AdFilters(max_age_days=7, model_prices={"iphone-x": PriceRange(), "iphone-11": PriceRange(min=1)})
    )
    db.commit()
    f = load_filters(db, pcfg)
    assert f.max_age_days == 7
    assert list(f.model_prices) == ["iphone-11"]  # empty ranges are dropped


def test_settings_api(db, monkeypatch):
    from fastapi.testclient import TestClient

    from app import jobs
    from app.main import create_app

    monkeypatch.setattr(jobs, "start_background_recompute", lambda: True)
    with TestClient(create_app()) as c:
        assert c.get("/settings").status_code == 200
        data = c.get("/api/settings/filters").json()
        assert data["filters"]["max_age_days"] == 3
        r = c.put(
            "/api/settings/filters", json={"max_age_days": 2, "price": {"min": 20_000_000, "max": None}}
        )
        assert r.status_code == 200 and r.json()["recomputing"] is True
        assert c.get("/api/meta").json()["filters"]["max_age_days"] == 2
        assert (
            c.put(
                "/api/settings/filters", json={"max_age_days": 2, "price": {"min": 9, "max": 1}}
            ).status_code
            == 422
        )
        bad = c.put("/api/settings/filters", json={"max_age_days": 2, "model_prices": {"nokia": {"min": 1}}})
        assert bad.status_code == 422
        assert c.put("/api/settings/filters", json={"max_age_days": 0}).status_code == 422
