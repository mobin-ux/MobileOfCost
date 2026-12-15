from app.scraper.extract import parse_post_detail, parse_search_page

SEARCH = {
    "list_widgets": [
        {
            "widget_type": "POST_ROW",
            "data": {
                "title": "16promax Zaa 256GB battery 91%",
                "token": "wahsi2UI",
                "middle_description_text": "۳۹۵,۰۰۰,۰۰۰ تومان",
                "top_description_text": "در حد نو",
                "red_text": "نردبان شده | فروشگاه",
                "action": {"payload": {"token": "wahsi2UI", "web_info": {"district_persian": "باغ فیض"}}},
            },
        },
        {"widget_type": "SOMETHING_ELSE", "data": {}},
    ],
    "pagination": {"has_next_page": True, "data": {"page": 1, "last_post_date": "x"}},
}

DETAIL = {
    "sections": [
        {
            "widgets": [
                {"widget_type": "LEGEND_TITLE_ROW", "data": {"title": "16promax Zaa 256GB battery 91%"}},
                {"widget_type": "DESCRIPTION_ROW", "data": {"text": "انتشار آگهی", "small": True}},
                {"widget_type": "DESCRIPTION_ROW", "data": {"text": "دستگاه سالم و درحد نو"}},
                {
                    "widget_type": "UNEXPANDABLE_ROW",
                    "data": {"title": "حافظهٔ داخلی", "value": "۲۵۶ گیگابایت"},
                },
                {
                    "widget_type": "SELECTOR_ROW",
                    "data": {
                        "action": {
                            "payload": {
                                "modal_page": {
                                    "widget_list": [
                                        {
                                            "widget_type": "UNEXPANDABLE_ROW",
                                            "data": {"title": "سلامت باتری", "value": "۹۱ درصد"},
                                        },
                                    ]
                                }
                            }
                        }
                    },
                },
            ]
        },
    ],
    "seo": {
        "bread_crumb": [
            {
                "search_data": {
                    "form_data": {
                        "data": {"brand_model": {"repeated_string": {"value": ["apple iphone 16 pro max"]}}}
                    }
                }
            }
        ]
    },
    "city": {"city_id": "1"},
    "category": "mobile-phones",
}


def test_parse_search_page():
    page = parse_search_page(SEARCH)
    assert len(page.items) == 1
    it = page.items[0]
    assert it.token == "wahsi2UI" and it.is_shop and it.is_promoted and it.district == "باغ فیض"
    assert page.next_pagination == {"page": 1, "last_post_date": "x"}


def test_parse_post_detail_reads_modal_fields():
    d = parse_post_detail("wahsi2UI", DETAIL)
    assert d.description == "دستگاه سالم و درحد نو"
    assert d.attrs["حافظهٔ داخلی"] == "۲۵۶ گیگابایت"
    assert d.attrs["سلامت باتری"] == "۹۱ درصد"
    assert d.brand_model == "apple iphone 16 pro max"
    assert d.city_id == "1"
