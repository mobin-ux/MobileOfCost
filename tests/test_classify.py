import pytest

from app.scraper.classify import (
    RawListing,
    classify,
    detect_flags,
    detect_models,
    is_fake_price,
    parse_battery,
    parse_region,
    parse_registration,
    parse_storage_value,
)
from app.textnorm import normalize


@pytest.mark.parametrize(
    "title, expected",
    [
        ("آیفون ۱۷ پرومکس za/a 256 باطری 100", [("17", "pro_max")]),
        ("16promax Zaa 256GB battery 91%", [("16", "pro_max")]),
        ("iphon13promax", [("13", "pro_max")]),
        ("آیفون 17 نرمال ۲۵۶ سفید نات اکتیو", [("17", "base")]),
        ("۱۲ pro در حد", [("12", "pro")]),
        ("ایفون 16پرو مکث با ریجستر", [("16", "pro_max")]),
        ("iPhone 16e 128", [("16", "e")]),
        ("ایفون ایکس اس مکس", [("xs", "max")]),
        ("Iphone x 256GB LLA", [("x", None)]),
        ("آیفون ایر ۲۵۶", [("air", None)]),
        ("گارانتی ۱۸ ماهه ایفون ۱۳", [("13", None)]),  # "18 months" is not a model
    ],
)
def test_detect_models(title, expected):
    assert detect_models(normalize(title)) == expected


def test_multi_model_title_detected():
    nums = {n for n, _ in detect_models(normalize("IPhone /pro/Prmax 17 16 15 14 13 آیفون/ 11 12"))}
    assert len(nums) >= 5


def test_parse_storage_value():
    assert parse_storage_value("۲۵۶ گیگابایت") == 256
    assert parse_storage_value("۱ ترابایت") == 1024
    assert parse_storage_value("۲ ترابایت") == 2048


def test_parse_battery():
    assert parse_battery("۹۱ درصد", "") == 91
    assert parse_battery(None, normalize("سلامت باتری ۸۷٪")) == 87
    assert parse_battery(None, normalize("باتری 4000 میلی امپر")) is None
    assert parse_battery(None, normalize("battery 100%")) == 100


def test_parse_region():
    assert parse_region(normalize("iPhone 16 Pro Max ZA/A")) == "ZA"
    assert parse_region(normalize("پارت نامبر CH دو سیم")) == "CH"
    assert parse_region(normalize("iphone x 256 lla")) == "LL"
    assert parse_region(normalize("نسخه اروپا")) == "EU"
    assert parse_region(normalize("بدون پارت")) is None


def test_parse_registration():
    assert parse_registration(None, normalize("بدون رجیستر")) is False
    assert parse_registration(None, normalize("رجیستر نشده")) is False
    assert parse_registration(None, normalize("ریجستر شده با کارتن")) is True
    assert parse_registration("بله", "") is True
    assert parse_registration("خیر", "") is False
    assert parse_registration(None, "") is None


def test_flags_respect_negation(pcfg):
    assert "scratches" not in detect_flags(normalize("بدون ضربه بدون خط و خش بدون باز شدگی"), pcfg)
    assert "scratches" in detect_flags(normalize("کمی خط و خش دارد"), pcfg)
    assert "not_working" not in detect_flags(normalize("صفحه بدون پیکسل سوخته"), pcfg)
    assert "screen_cracked" not in detect_flags(
        normalize("فقط گلس محافظ روی صفحه شکسته و خود صفحه سالم است"), pcfg
    )
    assert "face_id_issue" in detect_flags(normalize("فیس آیدی ندارد"), pcfg)
    assert "battery_replaced" in detect_flags(normalize("باتری تعویض شده"), pcfg)


def test_fake_price():
    assert is_fake_price(111_111_111)
    assert is_fake_price(123_456_789)
    assert not is_fake_price(395_000_000)


def _raw(title, desc="", **attrs):
    base = {
        "وضعیت": "در حد نو",
        "حافظهٔ داخلی": "۲۵۶ گیگابایت",
        "اصالت برند": "اصل",
        "قیمت": "۳۹۵,۰۰۰,۰۰۰ تومان",
    }
    base.update(attrs)
    return RawListing(title=title, description=desc, attrs=base, price_text=None, search_condition=None)


def test_classify_valid(catalog, pcfg):
    model = catalog.get("iphone-16-pro-max")
    c = classify(
        _raw("16promax Zaa 256GB battery 91%", "بدون خط و خش", **{"سلامت باتری": "۹۱ درصد"}),
        model,
        catalog,
        pcfg,
    )
    assert c.included, c.exclude_reason
    assert (c.storage_gb, c.condition, c.battery_health, c.part_region, c.price) == (
        256,
        "like_new",
        91,
        "ZA",
        395_000_000,
    )


@pytest.mark.parametrize(
    "title, desc, attrs, reason",
    [
        ("آیفون ۱۶ پرومکس - اقساط با سفته", "", {}, "installment"),
        ("iphone 16 pro max", "", {"فروش قسطی": "دارد"}, "installment"),
        ("خریدار انواع آیفون", "", {}, "buyer_ad"),
        ("ایفون ۱۶ پرو مکس های کپی", "", {}, "non_original"),
        ("ایفون ۱۶ پرو مکس", "", {"اصالت برند": "غیر اصل"}, "non_original"),
        ("IPhone /pro/Prmax 17 16 15 14 13", "", {}, "multi_model"),
        ("Iphone 16 normal", "", {}, "model_mismatch"),
        ("ایفون ۱۶ پرو مکس", "فیس آیدی ندارد", {}, "defect"),
        ("ایفون ۱۶ پرو مکس", "", {"وضعیت صفحه‌نمایش": "ترک خورده یا شکسته"}, "defect"),
        ("ایفون ۱۶ پرو مکس", "", {"وضعیت": "نیاز به تعمیر"}, "needs_repair"),
        ("ایفون ۱۶ پرو مکس", "", {"حافظهٔ داخلی": "۱۲۸ گیگابایت"}, "invalid_storage"),
        ("ایفون ۱۶ پرو مکس", "", {"قیمت": "۱,۰۰۰ تومان"}, "price_invalid"),
        ("قاب ایفون ۱۶ پرو مکس", "", {}, "parts"),
    ],
)
def test_classify_exclusions(catalog, pcfg, title, desc, attrs, reason):
    c = classify(_raw(title, desc, **attrs), catalog.get("iphone-16-pro-max"), catalog, pcfg)
    assert c.exclude_reason == reason


def test_sealed_with_used_battery_is_like_new(catalog, pcfg):
    c = classify(
        _raw("ایفون ۱۶ پرو مکس", "", **{"وضعیت": "نو", "سلامت باتری": "۹۴ درصد"}),
        catalog.get("iphone-16-pro-max"),
        catalog,
        pcfg,
    )
    assert c.condition == "like_new"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("با عرض پوزش فروش به صورت اقساط نداریم", False),
        ("بدون اقساط فقط نقد", False),
        ("فروش قسطی نمی‌دهیم", False),
        ("فروش اقساطی انجام نمیشود", False),
        ("نقد و اقساط", True),
        ("اقساط ۱۲ ماهه با چک صیادی", True),
        ("بدون پیش پرداخت تا ۲۴ ماه", True),
        ("فروش با سفته بدون ضامن", True),
        ("پیش پرداخت ندارد", True),
        ("نقدی فقط", False),
    ],
)
def test_installment_detection(pcfg, text, expected):
    from app.scraper.classify import mentions_installment
    from app.textnorm import normalize

    assert mentions_installment(normalize(text), pcfg.kw("installment")) is expected
