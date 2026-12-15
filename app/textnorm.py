"""Persian text normalization helpers."""

from __future__ import annotations

import re

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_CHARS = str.maketrans(
    {
        "ي": "ی",
        "ى": "ی",
        "ك": "ک",
        "ۀ": "ه",
        "ة": "ه",
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ـ": "",  # tatweel
        "‌": " ",  # ZWNJ
        "‍": "",
        "‎": "",
        "‏": "",
        "‪": "",
        "‫": "",
        "‬": "",
        " ": " ",
        "٬": ",",
        "٫": ".",
        "٪": "%",
    }
)
_DIACRITICS = re.compile(r"[ً-ٰٟ]")
_SPACES = re.compile(r"[ \t\r\f\v]+")
_NON_DIGIT = re.compile(r"\D")


def to_ascii_digits(text: str) -> str:
    return text.translate(_DIGITS)


def normalize(text: str | None) -> str:
    """Lower-case, unify Arabic/Persian letters and digits, drop diacritics and ZWNJ."""
    if not text:
        return ""
    text = text.translate(_DIGITS).translate(_CHARS)
    text = _DIACRITICS.sub("", text)
    text = text.lower()
    text = _SPACES.sub(" ", text)
    return text.strip()


def first_int(text: str | None) -> int | None:
    """First integer in a (possibly Persian) string: '۹۱ درصد' -> 91."""
    if not text:
        return None
    m = re.search(r"\d+", to_ascii_digits(text))
    return int(m.group()) if m else None


def parse_price(text: str | None) -> int | None:
    """'۳۹۵,۰۰۰,۰۰۰ تومان' -> 395000000. 'توافقی' -> None."""
    if not text:
        return None
    digits = _NON_DIGIT.sub("", to_ascii_digits(text))
    if not digits:
        return None
    value = int(digits)
    return value if value > 0 else None
