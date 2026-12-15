from datetime import datetime, timedelta

from app.models import Listing, PriceSnapshot, ScrapeRun
from app.pricing.engine import clean_listings, compute_snapshots, shop_prices
from app.pricing.stats import mad_outlier_mask, percentile, summarize

NOW = datetime(2026, 12, 15, 12, 0, 0)


def test_percentile_matches_numpy_linear():
    s = [10, 20, 30, 40, 50]
    assert percentile(s, 50) == 30
    assert percentile(s, 25) == 20
    assert percentile(s, 15) == 16


def test_mad_removes_obvious_outliers():
    prices = [380, 385, 390, 392, 395, 400, 402, 405, 410, 120, 900]
    keep = mad_outlier_mask(prices, threshold=3.0)
    kept = [p for p, k in zip(prices, keep, strict=True) if k]
    assert 120 not in kept and 900 not in kept
    assert len(kept) == 9


def test_summarize_tiers_are_ordered():
    s = summarize([100, 110, 120, 130, 140, 150], 15, 50, 85)
    assert s.low <= s.median <= s.high
    assert s.n == 6


def test_shop_prices_buy_below_sell_with_min_profit(pcfg):
    p = shop_prices(380e6, 392e6, 418e6, "like_new", pcfg)
    assert p.buy_low < p.sell_low and p.buy_avg < p.sell_avg and p.buy_high < p.sell_high
    assert p.sell_avg - p.buy_avg >= pcfg.shop.min_profit
    assert p.sell_avg % pcfg.shop.rounding == 0


def _listing(token, price, registered=None, storage=256, condition="like_new", title="x"):
    return Listing(
        token=token,
        city_id="1",
        model_key="iphone-16-pro-max",
        title=title,
        price=price,
        storage_gb=storage,
        condition=condition,
        registered=registered,
        included=True,
        first_seen_at=NOW,
        last_seen_at=NOW,
        is_shop=False,
    )


def test_registered_and_unregistered_markets_are_cleaned_separately(pcfg):
    reg = [
        _listing(f"r{i}", p, None, title=f"r{i}")
        for i, p in enumerate([380, 385, 390, 392, 395, 400, 405, 410])
    ]
    unreg = [_listing(f"u{i}", p, False, title=f"u{i}") for i, p in enumerate([255, 260, 265, 280, 285, 290])]
    for l in reg + unreg:
        l.price *= 1_000_000
    _, clean = clean_listings(reg + unreg, pcfg)
    # none of the (legitimately cheaper) unregistered phones may be flagged as outliers
    assert all(not l.stat_outlier for l in unreg)
    assert len(clean) == len(reg) + len(unreg)


def test_duplicates_are_dropped(pcfg):
    a = _listing("a", 390_000_000, title="same title")
    b = _listing("b", 390_000_000, title="same title")
    pre, _ = clean_listings([a, b], pcfg)
    assert len(pre) == 1 and b.is_duplicate


def test_compute_snapshots_end_to_end(db, pcfg):
    run = ScrapeRun(status="running", started_at=NOW)
    db.add(run)
    db.flush()
    prices = [380, 385, 390, 392, 395, 400, 405, 410, 120]
    for i, p in enumerate(prices):
        db.add(_listing(f"t{i}", p * 1_000_000, title=f"t{i}"))
    old = _listing("old", 100_000_000, title="old")
    old.last_seen_at = NOW - timedelta(days=3)
    db.add(old)
    db.flush()
    n = compute_snapshots(db, run.id, pcfg, window_hours=8, now=NOW)
    assert n > 0
    snap = db.query(PriceSnapshot).filter_by(storage_gb=256, condition="like_new", variant="all").one()
    assert snap.sample_size == 8  # 120M removed as outlier, "old" outside window
    assert 385_000_000 <= snap.ask_median <= 400_000_000
    assert snap.buy_avg < snap.sell_avg
