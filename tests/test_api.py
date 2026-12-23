from fastapi.testclient import TestClient


def make_client(db):  # db fixture configures an in-memory database
    from app.main import create_app

    return TestClient(create_app())


def test_health_catalog_meta(db):
    with make_client(db) as c:
        assert c.get("/api/health").json()["status"] == "ok"
        cat = c.get("/api/catalog").json()
        keys = {m["key"] for m in cat}
        assert {"iphone-x", "iphone-18-pro-max", "iphone-se-2022"} <= keys
        assert "variants" in c.get("/api/meta").json()


def test_pages_render(db):
    with make_client(db) as c:
        for path in (
            "/",
            "/search",
            "/deals",
            "/calculator",
            "/runs",
            "/settings",
            "/model/iphone-16-pro-max",
        ):
            r = c.get(path)
            assert r.status_code == 200, path
        assert c.get("/model/nope").status_code == 404


def test_empty_prices_and_csv(db):
    with make_client(db) as c:
        assert c.get("/api/prices").json()["items"] == []
        r = c.get("/api/export/prices.csv")
        assert r.status_code == 200 and r.text.startswith("﻿")


def test_calculator_endpoint(db):
    with make_client(db) as c:
        r = c.post(
            "/api/calculator/evaluate",
            json={"model_key": "iphone-13", "storage_gb": 128, "market_price": 80_000_000},
        )
        assert r.status_code == 200
        assert r.json()["verdict"] == "buy"
        assert (
            c.post("/api/calculator/evaluate", json={"model_key": "bad", "storage_gb": 1}).status_code == 422
        )


def test_manual_run_is_open_but_has_cooldown(db, monkeypatch):
    from datetime import timedelta

    from app import jobs
    from app.models import ScrapeRun, utcnow

    started = []
    monkeypatch.setattr(jobs, "start_background_cycle", lambda trigger: started.append(trigger) or True)
    with make_client(db) as c:
        assert c.post("/api/runs").status_code == 202
        assert started == ["manual"]

        db.add(ScrapeRun(trigger="scheduled", status="success", started_at=utcnow() - timedelta(minutes=3)))
        db.commit()
        r = c.post("/api/runs")
        assert r.status_code == 429 and "دقیقه" in r.json()["detail"]

        db.add(ScrapeRun(trigger="scheduled", status="running", started_at=utcnow()))
        db.commit()
        assert c.post("/api/runs").status_code == 409
        assert len(started) == 1


def test_phone_search(db):
    from app.models import Listing, utcnow

    def add(token, model, storage, price, **kw):
        db.add(
            Listing(
                token=token, city_id="4", model_key=model, storage_gb=storage, price=price, condition="like_new",
                included=True, stat_outlier=False, is_duplicate=False, first_seen_at=utcnow(),
                last_seen_at=utcnow(), title=kw.pop("title", token), **kw,
            )
        )  # fmt: skip

    add("a", "iphone-13-pro-max", 256, 200_000_000, color="آبی", battery_health=90)
    add("b", "iphone-13-pro-max", 256, 190_000_000, color="طلایی", battery_health=80)
    add("c", "iphone-13", 128, 130_000_000, registered=False)
    add("d", "iphone-x", 64, 40_000_000)
    db.commit()
    with make_client(db) as c:

        def tokens(**params):
            r = c.get("/api/search", params=params)
            assert r.status_code == 200, r.text
            return [i["token"] for i in r.json()["items"]]

        assert tokens(q="۱۳ پرومکس ۲۵۶ آبی") == ["a"]
        assert tokens(q="13 pro max", sort="price") == ["b", "a"]
        assert sorted(tokens(q="آیفون ۱۳")) == ["a", "b", "c"]
        assert tokens(q="x") == ["d"]  # not the x of "max"
        assert tokens(q="iphone 8") == []
        assert tokens(battery_min=85) == ["a"]
        assert tokens(market="unregistered") == ["c"]
        assert tokens(price_max=50_000_000) == ["d"]
        assert len(tokens()) == 4
