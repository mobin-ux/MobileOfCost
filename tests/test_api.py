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
        for path in ("/", "/deals", "/calculator", "/runs", "/settings", "/model/iphone-16-pro-max"):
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


def test_admin_token_protects_manual_run(db, monkeypatch):
    from app.settings import get_settings

    monkeypatch.setattr(get_settings(), "admin_token", "secret")
    with make_client(db) as c:
        assert c.post("/api/runs").status_code == 401
