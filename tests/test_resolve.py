"""Which phone does an ad really sell? Cases are real Isfahan ads that used to be dropped or misfiled."""

import asyncio
import json

import httpx
import pytest

from app.scraper.classify import detect_models, resolve_model
from app.scraper.pipeline import scrape
from app.settings import Settings
from app.textnorm import normalize


@pytest.mark.parametrize(
    ("title", "desc", "brand", "found_under", "model", "reason"),
    [
        # Divar pads the X page with SE / XR ads
        ("ایفون se2020", "", "اپل iPhone SE (2020)", "iphone-x", "iphone-se-2020", None),
        ("ایفون  ۶۴se 2020", "", "اپل iPhone SE (2020)", "iphone-x", "iphone-se-2020", None),
        ("Iphone xr 128 g", "", "اپل iPhone XR", "iphone-x", "iphone-xr", None),
        ("ایفنxs", "", "اپل iPhone XS", "iphone-xr", "iphone-xs", None),
        # the seller picked the wrong category: the title wins
        ("آیفون 16 پرو مکس ze", "", "اپل iPhone 16 Plus", "iphone-16-plus", "iphone-16-pro-max", None),
        ("ایفون۱۳پرومکس", "", "اپل iPhone 18 Pro Max", "iphone-18-pro-max", "iphone-13-pro-max", None),
        ("ایفون 17e / 256", "", "اپل iPhone 17", "iphone-17", "iphone-17e", None),
        # vague titles
        ("گوشی ایفون", "آیفون ۱۳ نرمال ۱۲۸", "اپل iPhone 13", "iphone-13", "iphone-13", None),
        ("با ریجستر و مهلت تست", "گوشی تمیز", "اپل iPhone 17 Pro Max", "iphone-17-pro-max", "iphone-17-pro-max", None),
        ("iphone13/bat78", "", "اپل iPhone 13", "iphone-13", "iphone-13", None),
        ("آیفون ۱۳", "", "اپل iPhone 13 Pro", "iphone-13-pro", "iphone-13-pro", None),
        ("آیفون ۱۷ پرو/ مکس", "", "اپل iPhone 17 Pro Max", "iphone-17-pro-max", "iphone-17-pro-max", None),
        ("ایفون سیزده پرو", "", None, None, "iphone-13-pro", None),
        # what the seller wants in exchange is not what they sell
        ("آیفون iPhone 17 pro معاوضه با 16 PRO", "", "اپل iPhone 17 Pro", "iphone-17-pro", "iphone-17-pro", None),
        ("معاوضه با آیفون", "دوچرخه", "اپل iPhone 13", "iphone-13", "iphone-13", "exchange_only"),
        # not ours
        ("ایفون ۸ پلاس", "", "اپل iPhone 8 Plus", "iphone-se-2020", None, "out_of_range_model"),
        ("فروش موبایل", "سامسونگ", "سامسونگ Galaxy A10", None, None, "out_of_range_model"),
        ("آیفون 15 16 17", "", "اپل iPhone 15", "iphone-15", "iphone-15", "multi_model"),
        ("ایفون۱۲فیس لیفت ۱۷ پرو", "", "اپل iPhone 12", "iphone-12", "iphone-12", "multi_model"),
    ],
)  # fmt: skip
def test_resolve_model(catalog, title, desc, brand, found_under, model, reason):
    fallback = catalog.get(found_under) if found_under else None
    got, why = resolve_model(normalize(title), normalize(desc), brand, fallback, catalog)
    assert (got.key if got else None, why) == (model, reason)


def test_every_model_name_resolves_to_itself(catalog):
    for m in catalog.models:
        for name in (m.name, m.name_fa):
            got, why = resolve_model(normalize(name), "", None, m, catalog)
            assert got is m and why is None, name
        if m.divar_slug:
            assert catalog.by_brand_field(m.divar_slug.replace("apple iphone", "اپل iPhone")) is m


@pytest.mark.parametrize(
    "text", ["۱۷ e sim کانادا", "۱۸ ماه گارانتی", "تا هجده ماه", "باتری ۸۶ درصد", "قیمت 13.5"]
)
def test_numbers_that_are_not_models(text):
    assert ("17", "e") not in detect_models(normalize(text))
    assert text.startswith("۱۷") or detect_models(normalize(text)) == []


def test_broad_search_adds_missing_ads_and_keeps_the_right_model(db, catalog):
    """One ad comes back from two model pages, one only from the text search, one is an iPhone 7."""
    from datetime import datetime

    from app import db as dbmod
    from app.models import Listing
    from app.pricing.config import get_pricing_config
    from app.scraper.pipeline import classify_all

    ads = {
        "se": ("ایفون se2020", "اپل iPhone SE (2020)"),
        "17e": ("ایفون 17e", "اپل iPhone 17"),
        "old": ("ایفون ۷", "اپل iPhone 7"),
    }
    pages = {"apple iphone se (2020)": ["se"], "apple iphone x": ["se"]}
    fetched = []

    def handler(request):
        if request.url.path.endswith("/search"):
            search = json.loads(request.content)["search_data"]
            slug = (
                search["form_data"]["data"]
                .get("brand_model", {})
                .get("repeated_string", {})
                .get("value", [None])[0]
            )
            tokens = list(ads) if search.get("query") else pages.get(slug, [])
            rows = [
                {"widget_type": "POST_ROW", "data": {"token": t, "title": ads[t][0], "middle_description_text": "۵۰,۰۰۰,۰۰۰ تومان"}}
                for t in tokens
            ]  # fmt: skip
            return httpx.Response(200, json={"list_widgets": rows, "pagination": {"has_next_page": False}})
        token = request.url.path.rsplit("/", 1)[-1]
        fetched.append(token)
        attrs = {"برند و مدل": ads[token][1], "وضعیت": "در حد نو", "حافظهٔ داخلی": "۱۲۸ گیگابایت"}
        widgets = [
            {"widget_type": "UNEXPANDABLE_ROW", "data": {"title": k, "value": v}} for k, v in attrs.items()
        ]
        return httpx.Response(200, json={"sections": [{"widgets": widgets}]})

    now = datetime(2026, 12, 23, 12)
    settings = Settings(requests_per_second=0, city_ids="4", broad_queries="آیفون")
    for _ in range(2):  # the second run must not undo the classification
        stats = asyncio.run(scrape(settings, catalog, now, transport=httpx.MockTransport(handler)))
        assert stats.errors == 0 and stats.listings_seen == 2
        with dbmod.session_scope() as s:
            classify_all(s, catalog, get_pricing_config())
        with dbmod.session_scope() as s:
            got = {l.token: (l.model_key, l.exclude_reason) for l in s.query(Listing)}
        assert got == {"se": ("iphone-se-2020", None), "17e": ("iphone-17e", None)}
    assert sorted(fetched) == ["17e", "se"]
