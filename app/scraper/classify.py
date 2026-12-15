"""Classify a Divar listing: extract specs from fields/text and decide whether it is a valid sample.

Pure functions only — rules come from ``config/pricing.yaml`` and ``config/catalog.yaml``,
so listings can be re-classified at any time without re-scraping.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.catalog import Catalog, PhoneModel
from app.pricing.config import PricingConfig
from app.textnorm import first_int, normalize, parse_price

# Divar structured field titles (normalized)
F_STATUS = normalize("وضعیت")
F_STORAGE = normalize("حافظهٔ داخلی")
F_RAM = normalize("مقدار رم")
F_COLOR = normalize("رنگ")
F_SIM = normalize("تعداد سیم‌کارت")
F_ORIGINAL = normalize("اصالت برند")
F_PRICE = normalize("قیمت")
F_EXCHANGE = normalize("مایل به معاوضه")
F_CAMERA = normalize("وضعیت دوربین")
F_SCREEN = normalize("وضعیت صفحه‌نمایش")
F_BODY = normalize("وضعیت بدنه")
F_BATTERY = normalize("سلامت باتری")
F_BOX = normalize("وضعیت جعبه دستگاه")
F_INSTALLMENT = normalize("فروش قسطی")
F_WARRANTY = normalize("گارانتی")
F_TRANSFER = normalize("انتقال مالکیت")

CONDITIONS = ("new", "like_new", "used")

_YES = {"دارد", "بله", "هستم", "هست", "yes"}


@dataclass
class RawListing:
    title: str
    description: str | None
    attrs: dict[str, str] | None
    price_text: str | None
    search_condition: str | None
    is_shop: bool = False


@dataclass
class Classification:
    price: int | None = None
    storage_gb: int | None = None
    ram_gb: int | None = None
    color: str | None = None
    condition: str | None = None
    sim_count: int | None = None
    is_original: bool | None = None
    part_region: str | None = None
    registered: bool | None = None
    not_active: bool | None = None
    battery_health: int | None = None
    battery_cycles: int | None = None
    body_status: str | None = None
    screen_status: str | None = None
    camera_status: str | None = None
    has_box: bool | None = None
    has_warranty: bool | None = None
    installment: bool | None = None
    exchange: bool | None = None
    flags: list[str] = field(default_factory=list)
    included: bool = False
    exclude_reason: str | None = None


# ───────────────────────────── model detection ─────────────────────────────

_UNIT_AFTER = r"(?!\s*(?:ماه|روز|سال|ساعت|میلیون|میلیارد|ملیون|تومن|تومان|درصد|%|گیگ|گیگابایت|gb|g\b|ترا|tb|سایکل|عدد|نفر|دقیقه|بار))"
_VARIANT = (
    r"(?P<var>pro\s*max|promax|pro|plus|mini|normal|air|"
    r"پرو\s*(?:مکس|ماکس|مکث|مگس|مکص)|پرو|پلاس|مینی|نرمال|معمولی|ایر|مکس|max|pm|e(?![a-z])|\+)?"
)
_NUM_RE = re.compile(r"(?<![\d.,/:])(1[1-8])(?![\d.,/:])" + _UNIT_AFTER + r"\s*" + _VARIANT)
_X_RE = re.compile(
    r"(?<![a-z0-9])(?P<x>xs\s*max|xsmax|xs|xr|x)(?![a-z0-9])|(?P<xfa>ایکس\s*اس\s*مکس|ایکس\s*اس|ایکس\s*ار|ایکس)"
)
_SE_RE = re.compile(r"(?<![a-z0-9])se\s*(?P<gen>2020|2022|2|3)?(?![a-z0-9])|\bاس\s*ای\b")
_AIR_RE = re.compile(r"(?:iphone|ایفون)\s*(?:air|ایر)(?![a-z])|(?<![a-z])air(?![a-z])|\bایر\b")

_VAR_MAP = {
    "promax": "pro_max",
    "pm": "pro_max",
    "max": "pro_max",
    "مکس": "pro_max",
    "پرومکس": "pro_max",
    "پروماکس": "pro_max",
    "pro": "pro",
    "پرو": "pro",
    "plus": "plus",
    "پلاس": "plus",
    "+": "plus",
    "mini": "mini",
    "مینی": "mini",
    "normal": "base",
    "نرمال": "base",
    "معمولی": "base",
    "air": "air",
    "ایر": "air",
    "e": "e",
}


def _variant_token(raw: str | None) -> str | None:
    if not raw:
        return None
    compact = re.sub(r"\s+", "", raw)
    if compact in ("promax", "پرومکس", "پروماکس", "پرومکث", "پرومگس", "پرومکص"):
        return "pro_max"
    return _VAR_MAP.get(compact)


def detect_models(title_norm: str) -> list[tuple[str, str | None]]:
    """Return (number, variant) pairs mentioned in a normalized title.

    variant None = unspecified, "base" = explicitly the base model.
    """
    found: list[tuple[str, str | None]] = []
    for m in _NUM_RE.finditer(title_norm):
        var = _variant_token(m.group("var"))
        if var == "air":
            found.append(("air", None))
        else:
            found.append((m.group(1), var))
    for m in _X_RE.finditer(title_norm):
        raw = re.sub(r"\s+", "", m.group("x") or m.group("xfa"))
        mapping = {
            "xsmax": ("xs", "max"),
            "xs": ("xs", None),
            "xr": ("xr", None),
            "x": ("x", None),
            "ایکساسمکس": ("xs", "max"),
            "ایکساس": ("xs", None),
            "ایکسار": ("xr", None),
            "ایکس": ("x", None),
        }
        if raw in mapping:
            found.append(mapping[raw])
    for m in _SE_RE.finditer(title_norm):
        gen = m.groupdict().get("gen")
        found.append(("se", {"2": "2020", "2020": "2020", "3": "2022", "2022": "2022"}.get(gen or "")))
    if _AIR_RE.search(title_norm) and not any(n == "air" for n, _ in found):
        found.append(("air", None))
    return found


def is_compatible(det: tuple[str, str | None], model: PhoneModel) -> bool:
    number, variant = det
    if number != model.number:
        return False
    if variant is None:
        return True
    if variant == "base":
        return model.variant is None
    if model.number == "xs" and variant == "pro_max":
        variant = "max"
    return variant == model.variant


# ───────────────────────────── field parsers ─────────────────────────────


def parse_storage_value(value: str | None) -> int | None:
    if not value:
        return None
    v = normalize(value)
    n = first_int(v)
    if n is None:
        return None
    if "ترا" in v or "tb" in v:
        return n * 1024
    return n


_STORAGE_TXT = re.compile(
    r"(?<![\d.])(64|128|256|512|1024)(?![\d.])\s*(?:گیگ|gb|g\b|گ\b)?|(?<![\d.])([12])\s*(?:tb|ترا|ترابایت|تری)"
)


def parse_storage_text(text: str, allowed: tuple[int, ...]) -> int | None:
    found: set[int] = set()
    for m in _STORAGE_TXT.finditer(text):
        val = int(m.group(1)) if m.group(1) else int(m.group(2)) * 1024
        if val in allowed:
            found.add(val)
    return found.pop() if len(found) == 1 else None


_BATTERY_RE = re.compile(
    r"(?:باتری|باطری|بطری|بتری|battery|سلامت)\s*(?:سلامت|هلث|health)?\s*[:=\-]?\s*(\d{2,3})(?!\d)\s*(?:%|درصد)?"
    r"|(?<!\d)(\d{2,3})\s*(?:%|درصد)\s*(?:سلامت|باتری|باطری|battery)"
)
_CYCLE_RE = re.compile(
    r"(?:سایکل|سیکل|cycle(?:\s*count)?)\s*[:=\-]?\s*(\d{1,4})|(\d{1,4})\s*(?:سایکل|سیکل|cycle)"
)


def parse_battery(field_value: str | None, text: str) -> int | None:
    v = first_int(field_value)
    if v is not None and 40 <= v <= 100:
        return v
    for m in _BATTERY_RE.finditer(text):
        val = int(m.group(1) or m.group(2))
        if 50 <= val <= 100:
            return val
    return None


def parse_cycles(text: str) -> int | None:
    m = _CYCLE_RE.search(text)
    if not m:
        return None
    val = int(m.group(1) or m.group(2))
    return val if val <= 3000 else None


_REGION_PATTERNS: list[tuple[str, re.Pattern]] = [
    (
        "CH",
        re.compile(
            r"(?<![a-z])(?:ch\s*/?\s*a|cha|ch|zp\s*/?\s*a|zp)(?![a-z])|پارت\s*چین|نسخه\s*چین|ورژن\s*چین|سی\s*اچ|هنگ\s*کنگ"
        ),
    ),
    ("ZA", re.compile(r"(?<![a-z])(?:za\s*/?\s*a|zaa|za)(?![a-z])|سنگاپور|زد\s*ا(?:\s|$)")),
    ("LL", re.compile(r"(?<![a-z])(?:ll\s*/?\s*a|lla|ll)(?![a-z])|امریکا|امریکایی|ال\s*ال")),
    (
        "EU",
        re.compile(
            r"(?<![a-z])(?:zd\s*/?\s*a|zd|eu|b\s*/\s*a|d\s*/\s*a|ql\s*/\s*a|y\s*/\s*a)(?![a-z])|اروپا"
        ),
    ),
    ("JP", re.compile(r"(?<![a-z])(?:j\s*/\s*a|ja)(?![a-z])|ژاپن|japan")),
    ("AE", re.compile(r"(?<![a-z])(?:ae\s*/\s*a|ae)(?![a-z])|امارات|دبی")),
    (
        "OTHER",
        re.compile(r"(?<![a-z])(?:hn|vn|th|kh|my|id|tu|pp|ru|rk|ah|ab|cl|br|lz|le|tq)\s*/\s*a(?![a-z])"),
    ),
]


def parse_region(text: str) -> str | None:
    best: tuple[int, str] | None = None
    for code, pattern in _REGION_PATTERNS:
        m = pattern.search(text)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), code)
    return best[1] if best else None


_REG_NEG = re.compile(
    r"(?:بدون|نات|غیر|بی)\s*(?:ریجستر|رجیستر|ریجیستر|رجیستری|ریجستری)"
    r"|(?:ریجستر|رجیستر|ریجیستر)\s*(?:نشده|نیست|نداره|ندارد|نمیشه|نمی شود|نشدہ|نکرده)"
)
_REG_POS = re.compile(r"ریجستر|رجیستر|ریجیستر|رجیستری|ریجستری|register")


def parse_registration(transfer_field: str | None, text: str) -> bool | None:
    if _REG_NEG.search(text):
        return False
    if _REG_POS.search(text):
        return True
    if transfer_field:
        value = normalize(transfer_field)
        if value in {"بله", "دارد"}:
            return True
        if value in {"خیر", "ندارد"}:
            return False
    return None


_SEALED_RE = re.compile(r"اکبند|پلمپ|پلمب|نات\s*اکتیو|not\s*active|sealed|اک بند")
_NOT_ACTIVE_RE = re.compile(r"نات\s*اکتیو|not\s*active")
_LIKE_NEW_RE = re.compile(r"در\s*حد\s*نو|درحدنو|مثل\s*نو|مشابه\s*اکبند")
_USED_RE = re.compile(r"کارکرده|دست\s*دوم")
_DUAL_SIM_RE = re.compile(r"دو\s*سیم|دوسیم|2\s*سیم|dual\s*sim")

_STATUS_MAP = {
    normalize("نو"): "new",
    normalize("در حد نو"): "like_new",
    normalize("کارکرده"): "used",
    normalize("نیازمند تعمیر"): "needs_repair",
    normalize("نیاز به تعمیر"): "needs_repair",
}

_PUNCT_SPLIT = re.compile(r"[.,،!؟?\n؛;:()\-/]")
_PRE_NEG = re.compile(r"(?:^|\s)(?:بدون|هیچ|عاری از|نه|فاقد)(?:\s|$)")
_POST_NEG = re.compile(
    r"^\s*(?:\S+\s+){0,2}?(?:ندار|نداره|ندارد|نیست|نشده|نخورده|نداشته|نمیخوره|نمیبینید|نداریم)"
)


def _negated(text: str, start: int, end: int) -> bool:
    before = text[max(0, start - 25) : start]
    before = _PUNCT_SPLIT.split(before)[-1]
    if _PRE_NEG.search(before):
        return True
    after = text[end : end + 25]
    after = _PUNCT_SPLIT.split(after)[0]
    return bool(_POST_NEG.search(after))


def _near(text: str, start: int, words: list[str]) -> bool:
    clause = _PUNCT_SPLIT.split(text[max(0, start - 25) : start])[-1]
    return any(w in clause for w in words)


def detect_flags(text: str, cfg: PricingConfig) -> list[str]:
    flags: list[str] = []
    for name, rule in cfg.flags.items():
        for pattern in rule.compiled:
            hit = False
            for m in pattern.finditer(text):
                if rule.negatable and _negated(text, m.start(), m.end()):
                    continue
                if rule.ignore_near and _near(text, m.start(), rule.ignore_near):
                    continue
                hit = True
                break
            if hit:
                flags.append(name)
                break
    return flags


# Only the bare words can be negated — «بدون ضامن» / «بدون پیش پرداخت» are themselves installment offers.
_INSTALLMENT_CORE = {normalize(w) for w in ("اقساط", "اقساطی", "قسطی", "قسط")}
_INST_POST_NEG = re.compile(r"^\s*(?:\S+\s+){0,3}?(?:ندار\S*|نیست|نمی\S*|نمی\s+\S+|انجام\s+نمی\S*)")


def mentions_installment(text: str, words: list[str]) -> bool:
    """True if the ad offers installments; ignores «اقساط نداریم» / «بدون اقساط» / «فروش قسطی نمی‌دهیم»."""
    for w in words:
        if not w:
            continue
        start = text.find(w)
        while start >= 0:
            end = start + len(w)
            while end < len(text) and not text[end].isspace() and text[end] not in "،,.!؟?":
                end += 1  # extend to the whole word («اقساط» → «اقساطی»)
            before = _PUNCT_SPLIT.split(text[max(0, start - 25) : start])[-1]
            after = _PUNCT_SPLIT.split(text[end : end + 30])[0]
            # «سفته نمی‌خواد» / «پیش پرداخت ندارد» still describe an installment offer → only core words negate
            negated = w in _INSTALLMENT_CORE and bool(_INST_POST_NEG.search(after) or _PRE_NEG.search(before))
            if not negated:
                return True
            start = text.find(w, start + 1)
    return False


def _contains_any(text: str, words: list[str]) -> bool:
    return any(w and w in text for w in words)


def is_fake_price(price: int) -> bool:
    digits = str(price)
    significant = digits.rstrip("0")
    if len(significant) >= 4 and len(set(significant)) == 1:  # 111111111, 999999
        return True
    if len(significant) >= 5 and significant in "1234567890123456789":  # 123456789
        return True
    return False


def _status_grade(value: str | None) -> str | None:
    return normalize(value) if value else None


# ───────────────────────────── main entry ─────────────────────────────


def classify(raw: RawListing, model: PhoneModel, catalog: Catalog, cfg: PricingConfig) -> Classification:
    attrs = {normalize(k): v for k, v in (raw.attrs or {}).items()}
    title = normalize(raw.title)
    desc = normalize(raw.description)
    text = f"{title}\n{desc}"
    c = Classification()

    # ── price ──
    c.price = parse_price(attrs.get(F_PRICE)) or parse_price(raw.price_text)

    # ── specs ──
    c.storage_gb = parse_storage_value(attrs.get(F_STORAGE)) or parse_storage_text(text, model.storages)
    c.ram_gb = parse_storage_value(attrs.get(F_RAM))
    c.color = attrs.get(F_COLOR)
    c.sim_count = first_int(attrs.get(F_SIM)) or (2 if _DUAL_SIM_RE.search(text) else None)
    orig = attrs.get(F_ORIGINAL)
    c.is_original = None if orig is None else normalize(orig) == normalize("اصل")
    c.part_region = parse_region(text)
    c.registered = parse_registration(attrs.get(F_TRANSFER), text)
    c.not_active = bool(_NOT_ACTIVE_RE.search(text)) or None
    c.battery_health = parse_battery(attrs.get(F_BATTERY), text)
    c.battery_cycles = parse_cycles(text)
    c.body_status = attrs.get(F_BODY)
    c.screen_status = attrs.get(F_SCREEN)
    c.camera_status = attrs.get(F_CAMERA)
    box = attrs.get(F_BOX)
    c.has_box = None if box is None else normalize(box) in _YES
    warranty = attrs.get(F_WARRANTY)
    c.has_warranty = None if warranty is None else normalize(warranty) in _YES
    inst = attrs.get(F_INSTALLMENT)
    c.installment = (inst is not None and normalize(inst) in _YES) or mentions_installment(
        text, cfg.kw("installment")
    )
    exch = attrs.get(F_EXCHANGE)
    c.exchange = None if exch is None else normalize(exch) in _YES

    # ── condition ──
    status_field = attrs.get(F_STATUS) or raw.search_condition
    cond = _STATUS_MAP.get(normalize(status_field)) if status_field else None
    if cond is None:
        if _SEALED_RE.search(text):
            cond = "new"
        elif _LIKE_NEW_RE.search(text):
            cond = "like_new"
        elif _USED_RE.search(text):
            cond = "used"
    if cond == "new" and (
        (c.battery_health is not None and c.battery_health < 100)
        or (c.battery_cycles is not None and c.battery_cycles > 10)
    ):
        cond = "like_new"  # a sealed phone always shows 100% / ~0 cycles
    c.condition = cond

    # ── flags from text + structured fields ──
    flags = detect_flags(text, cfg)
    screen = _status_grade(c.screen_status)
    if screen and ("شکست" in screen or "ترک" in screen or "پیکسل" in screen):
        flags.append("screen_cracked")
    if screen and "تعویض" in screen:
        flags.append("screen_replaced")
    camera = _status_grade(c.camera_status)
    if camera and "سالم" not in camera:
        flags.append("camera_issue")
    body = _status_grade(c.body_status)
    if body and ("شکست" in body or "ترک" in body):
        flags.append("back_cracked")
    c.flags = sorted(set(flags))

    c.exclude_reason = _exclude_reason(c, raw, title, text, model, catalog, cfg)
    c.included = c.exclude_reason is None
    return c


def _exclude_reason(
    c: Classification,
    raw: RawListing,
    title: str,
    text: str,
    model: PhoneModel,
    catalog: Catalog,
    cfg: PricingConfig,
) -> str | None:
    f = cfg.filters
    o = cfg.outliers
    if c.price is None:
        return "no_price"
    if c.price < o.min_price or c.price > o.max_price or is_fake_price(c.price):
        return "price_invalid"
    if f.exclude_buyer_ads and _contains_any(title, cfg.kw("buyer_ad")):
        return "buyer_ad"
    detections = detect_models(title)
    numbers = {n for n, _ in detections}
    if f.exclude_multi_model and (len(numbers) >= 2 or _contains_any(title, cfg.kw("multi_model"))):
        return "multi_model"
    if f.exclude_model_mismatch and detections and not any(is_compatible(d, model) for d in detections):
        return "model_mismatch"
    if f.exclude_installment and c.installment:
        return "installment"
    if f.exclude_non_original and (c.is_original is False or _contains_any(text, cfg.kw("non_original"))):
        return "non_original"
    if f.exclude_parts and (
        any(title.startswith(p) for p in cfg.kw("parts_title_prefix"))
        or _contains_any(text, cfg.kw("parts_any"))
    ):
        return "parts"
    if f.exclude_exchange_only and _contains_any(text, cfg.kw("exchange_only")):
        return "exchange_only"
    if c.condition == "needs_repair":
        return "needs_repair"
    if f.exclude_defects and any(cfg.flags[fl].major for fl in c.flags if fl in cfg.flags):
        return "defect"
    if c.storage_gb is None:
        return "no_storage"
    if c.storage_gb not in model.storages:
        return "invalid_storage"
    if c.condition not in CONDITIONS:
        return "no_condition"
    if f.exclude_shop_ads and raw.is_shop:
        return "shop_ad"
    return None
