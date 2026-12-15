"""Turn Divar API JSON into plain data objects. No business rules here."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.jalali import parse_published


@dataclass
class SearchItem:
    token: str
    title: str
    price_text: str | None
    condition_text: str | None
    red_text: str | None
    district: str | None
    image_url: str | None
    is_shop: bool
    is_promoted: bool
    sort_date: datetime | None = None  # UTC, naive


@dataclass
class SearchPage:
    items: list[SearchItem]
    next_pagination: dict | None


@dataclass
class PostDetail:
    token: str
    title: str = ""
    description: str = ""
    attrs: dict[str, str] = field(default_factory=dict)
    brand_model: str | None = None
    category: str | None = None
    city_id: str | None = None
    meta_text: str = ""  # «انتشار آگهی: ...  آخرین به‌روزرسانی: ...»
    published_at: datetime | None = None


_PROMOTED_MARKERS = ("نردبان", "پله", "فوری")


def parse_search_page(data: dict[str, Any]) -> SearchPage:
    items: list[SearchItem] = []
    for widget in data.get("list_widgets") or []:
        if widget.get("widget_type") != "POST_ROW":
            continue
        d = widget.get("data") or {}
        token = d.get("token") or (((d.get("action") or {}).get("payload") or {}).get("token"))
        if not token:
            continue
        web_info = ((d.get("action") or {}).get("payload") or {}).get("web_info") or {}
        red = d.get("red_text") or ""
        tag = ((d.get("image_top_left_tag") or {}).get("text")) or ""
        info = ((widget.get("action_log") or {}).get("server_side_info") or {}).get("info") or {}
        items.append(
            SearchItem(
                token=token,
                title=(d.get("title") or "").strip(),
                price_text=d.get("middle_description_text"),
                condition_text=d.get("top_description_text"),
                red_text=red or None,
                district=web_info.get("district_persian"),
                image_url=d.get("image_url"),
                is_shop="فروشگاه" in red,
                is_promoted=any(m in red or m in tag for m in _PROMOTED_MARKERS),
                sort_date=_parse_iso(info.get("sort_date")),
            )
        )
    pagination = data.get("pagination") or {}
    next_page = pagination.get("data") if pagination.get("has_next_page") else None
    return SearchPage(items=items, next_pagination=next_page)


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.replace(tzinfo=None) if dt.utcoffset() is None else (dt - dt.utcoffset()).replace(tzinfo=None)


def _walk(node: Any, detail: PostDetail) -> None:
    if isinstance(node, dict):
        wtype = node.get("widget_type")
        data = node.get("data") if isinstance(node.get("data"), dict) else None
        if wtype and data is not None:
            if wtype == "UNEXPANDABLE_ROW":
                title, value = data.get("title"), data.get("value")
                if title and value is not None and title not in detail.attrs:
                    detail.attrs[title.strip()] = str(value).strip()
            elif wtype == "DESCRIPTION_ROW":
                text = (data.get("text") or "").strip()
                if data.get("small"):
                    detail.meta_text += text + "\n"
                elif text and not detail.description:
                    detail.description = text
            elif wtype == "LEGEND_TITLE_ROW" and not detail.title:
                detail.title = (data.get("title") or "").strip()
            elif wtype == "GROUP_INFO_ROW":
                for item in data.get("items") or []:
                    t, v = item.get("title"), item.get("value")
                    if t and v is not None:
                        detail.attrs.setdefault(t.strip(), str(v).strip())
        for value in node.values():
            _walk(value, detail)
    elif isinstance(node, list):
        for value in node:
            _walk(value, detail)


def parse_post_detail(token: str, data: dict[str, Any]) -> PostDetail:
    detail = PostDetail(token=token)
    _walk(data.get("sections") or [], detail)
    seo = data.get("seo") or {}
    for crumb in seo.get("bread_crumb") or []:
        form = ((crumb.get("search_data") or {}).get("form_data") or {}).get("data") or {}
        values = ((form.get("brand_model") or {}).get("repeated_string") or {}).get("value")
        if values:
            detail.brand_model = values[0]
            break
    if not detail.title:
        detail.title = ((seo.get("web_info") or {}).get("title") or "").strip()
    detail.published_at = parse_published(detail.meta_text) if detail.meta_text else None
    detail.category = data.get("category") if isinstance(data.get("category"), str) else None
    city = data.get("city") or {}
    detail.city_id = str(city.get("city_id")) if city.get("city_id") else None
    return detail
