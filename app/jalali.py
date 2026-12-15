"""Jalali (Persian) calendar helpers — enough to read Divar's «انتشار آگهی» dates."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from app.textnorm import normalize

MONTHS = {
    normalize(name): i
    for i, name in enumerate(
        [
            "فروردین",
            "اردیبهشت",
            "خرداد",
            "تیر",
            "مرداد",
            "شهریور",
            "مهر",
            "آبان",
            "آذر",
            "دی",
            "بهمن",
            "اسفند",
        ],
        1,
    )
}
IRAN_OFFSET = timedelta(hours=3, minutes=30)  # Iran Standard Time (no DST since 2022)


def jalali_to_gregorian(jy: int, jm: int, jd: int) -> tuple[int, int, int]:
    jy += 1595
    days = -355668 + 365 * jy + (jy // 33) * 8 + ((jy % 33) + 3) // 4 + jd
    days += (jm - 1) * 31 if jm < 7 else (jm - 7) * 30 + 186
    gy = 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        days -= 1
        gy += 100 * (days // 36524)
        days %= 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    gd = days + 1
    leap = (gy % 4 == 0 and gy % 100 != 0) or gy % 400 == 0
    month_days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    gm = 0
    while gm < 12 and gd > month_days[gm]:
        gd -= month_days[gm]
        gm += 1
    return gy, gm + 1, gd


_DATE_RE = re.compile(r"(\d{1,2})\s+(\S+)\s+(\d{4})\s*[،,]?\s*(?:(\d{1,2}):(\d{2}))?")


def parse_jalali_datetime(text: str) -> datetime | None:
    """'۲۴ آذر ۱۴۰۵، ۱۳:۵۷' (Tehran time) -> naive UTC datetime."""
    m = _DATE_RE.search(normalize(text))
    if not m:
        return None
    month = MONTHS.get(m.group(2))
    if not month:
        return None
    gy, gm, gd = jalali_to_gregorian(int(m.group(3)), month, int(m.group(1)))
    hour, minute = int(m.group(4) or 12), int(m.group(5) or 0)
    try:
        local = datetime(gy, gm, gd, hour, minute)
    except ValueError:
        return None
    return local - IRAN_OFFSET


def parse_published(meta_text: str) -> datetime | None:
    """Find «انتشار آگهی: ...» in Divar's small meta description."""
    norm = normalize(meta_text)
    idx = norm.find(normalize("انتشار آگهی"))
    if idx < 0:
        return None
    return parse_jalali_datetime(norm[idx:].split("\n", 1)[0])
