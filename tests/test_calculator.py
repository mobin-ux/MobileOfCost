from app.calculator.engine import EvaluateRequest, evaluate


def run(db, catalog, pcfg, ccfg, **kw):
    req = EvaluateRequest(model_key="iphone-15-pro", storage_gb=256, market_price=200_000_000, **kw)
    return evaluate(req, db, catalog, pcfg, ccfg)


def test_baseline_device(db, catalog, pcfg, ccfg):
    r = run(db, catalog, pcfg, ccfg)
    assert r.verdict == "buy"
    assert r.total_adjust == 0
    assert r.buy.low <= r.buy.fair <= r.buy.max < r.resale.fair
    assert r.expected_profit >= pcfg.shop.min_profit


def test_defects_lower_the_offer_and_raise_margin(db, catalog, pcfg, ccfg):
    base = run(db, catalog, pcfg, ccfg)
    worse = run(db, catalog, pcfg, ccfg, answers={"battery": 76, "body": "c", "functional": ["face_id"]})
    assert worse.buy.fair < base.buy.fair * 0.75
    assert worse.margin > base.margin
    assert "فیس‌آیدی خراب" in worse.flags
    assert worse.grade == "C"


def test_icloud_lock_rejects(db, catalog, pcfg, ccfg):
    r = run(db, catalog, pcfg, ccfg, answers={"security": ["icloud"]})
    assert r.verdict == "reject"
    assert r.buy is None


def test_no_market_data(db, catalog, pcfg, ccfg):
    r = evaluate(EvaluateRequest(model_key="iphone-15-pro", storage_gb=256), db, catalog, pcfg, ccfg)
    assert r.verdict == "no_data"


def test_sealed_uses_new_condition(db, catalog, pcfg, ccfg):
    r = run(db, catalog, pcfg, ccfg, answers={"registration": "sealed"})
    assert r.market.condition == "new"
    assert r.margin == pcfg.shop.margin("new")
