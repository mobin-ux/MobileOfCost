"""Persian UI labels (single source for API + frontend)."""

CONDITIONS = {"new": "نو / آکبند", "like_new": "در حد نو", "used": "کارکرده", "all": "همه وضعیت‌ها"}

VARIANTS = {
    "all": "بازار اصلی (رجیستر شده)",
    "unregistered": "رجیستر نشده",
    "registered": "فقط رجیستر قطعی",
    "part_ch": "پارت CH (دو سیم)",
    "part_za": "پارت ZA",
    "part_ll": "پارت LL (آمریکا)",
    "dual_sim": "دو سیم‌کارت",
    "individual": "فقط فروشندگان شخصی",
    "shop": "فقط فروشگاه‌ها",
}

CONFIDENCE = {"high": "بالا", "medium": "متوسط", "low": "کم", "insufficient": "ناکافی"}

EXCLUDE_REASONS = {
    "pending_detail": "در انتظار دریافت جزئیات",
    "too_old": "قدیمی‌تر از بازه سن آگهی",
    "other_city": "آگهی شهر دیگر",
    "price_out_of_range": "خارج از بازه قیمت تنظیم‌شده",
    "removed": "آگهی حذف شده",
    "unknown_model": "مدل ناشناخته",
    "out_of_range_model": "خارج از محدوده (قدیمی‌تر از X یا غیر آیفون)",
    "no_price": "بدون قیمت / توافقی",
    "price_invalid": "قیمت غیرواقعی",
    "buyer_ad": "آگهی خریدار",
    "multi_model": "آگهی چند مدلی / تبلیغاتی",
    "model_mismatch": "مدل عنوان با دسته‌بندی نمی‌خواند",
    "installment": "فروش اقساطی",
    "non_original": "غیر اصل / کپی",
    "parts": "قطعه / لوازم جانبی",
    "exchange_only": "فقط معاوضه",
    "needs_repair": "نیازمند تعمیر",
    "defect": "ایراد اساسی",
    "no_storage": "حافظه نامشخص",
    "invalid_storage": "حافظه نامعتبر برای این مدل",
    "no_condition": "وضعیت نامشخص",
    "shop_ad": "آگهی فروشگاه",
}

FLAGS = {
    "icloud_locked": "قفل آیکلود / شبکه",
    "face_id_issue": "ایراد فیس‌آیدی",
    "antenna_issue": "ایراد آنتن",
    "not_working": "خاموش / خراب",
    "water_damage": "آب‌خوردگی",
    "board_issue": "ایراد برد",
    "screen_cracked": "صفحه شکسته",
    "screen_replaced": "صفحه تعویضی",
    "battery_replaced": "باتری تعویضی",
    "unknown_part": "پیام قطعه ناشناخته",
    "opened": "باز شده / تعمیری",
    "back_cracked": "شکستگی بدنه",
    "scratches": "خط و خش",
    "truetone_off": "ترو‌تون خاموش",
    "camera_issue": "ایراد دوربین",
}

CITIES = {"1": "تهران", "3": "مشهد", "4": "اصفهان", "5": "تبریز", "6": "شیراز"}

REGIONS = {"CH": "CH", "ZA": "ZA", "LL": "LL", "EU": "اروپا", "JP": "ژاپن", "AE": "امارات", "OTHER": "سایر"}


def all_labels() -> dict:
    return {
        "conditions": CONDITIONS,
        "variants": VARIANTS,
        "confidence": CONFIDENCE,
        "exclude_reasons": EXCLUDE_REASONS,
        "flags": FLAGS,
        "regions": REGIONS,
        "cities": CITIES,
    }
