from app.textnorm import first_int, normalize, parse_price


def test_normalize_unifies_letters_digits_and_zwnj():
    assert normalize("آیفون ۱۶ پرو‌مکس") == "ایفون 16 پرو مکس"
    assert normalize("كيف ي") == "کیف ی"
    assert normalize("حافظهٔ داخلی") == "حافظه داخلی"


def test_parse_price():
    assert parse_price("۳۹۵,۰۰۰,۰۰۰ تومان") == 395_000_000
    assert parse_price("‏۲۴۵,۵۰۰,۰۰۰ تومان") == 245_500_000
    assert parse_price("توافقی") is None
    assert parse_price(None) is None


def test_first_int():
    assert first_int("۹۱ درصد") == 91
    assert first_int("ندارد") is None
