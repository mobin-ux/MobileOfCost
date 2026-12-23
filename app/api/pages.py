"""Server-rendered HTML shells; data is loaded from the JSON API by small vanilla-JS modules."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app import __version__
from app.catalog import get_catalog

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
templates = Jinja2Templates(directory=WEB_DIR / "templates")
templates.env.globals["version"] = __version__
# licensed font, installed next to the code by hand: without it the CSS falls back to system fonts
templates.env.globals["has_brand_font"] = (
    WEB_DIR / "static" / "fonts" / "yekan-bakh" / "YekanBakh-Regular.woff2"
).exists()

router = APIRouter(include_in_schema=False)


def _render(request: Request, name: str, page: str, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(request, name, {"page": page, **ctx})


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    return _render(request, "dashboard.html", "dashboard")


@router.get("/model/{key}", response_class=HTMLResponse)
def model_page(request: Request, key: str):
    model = get_catalog().get(key)
    if model is None:
        raise HTTPException(404, "model not found")
    return _render(request, "model.html", "dashboard", model=model)


@router.get("/search", response_class=HTMLResponse)
def search_page(request: Request):
    return _render(request, "search.html", "search")


@router.get("/deals", response_class=HTMLResponse)
def deals_page(request: Request):
    return _render(request, "deals.html", "deals")


@router.get("/calculator", response_class=HTMLResponse)
def calculator_page(request: Request):
    return _render(request, "calculator.html", "calculator")


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    return _render(request, "settings.html", "settings")


@router.get("/runs", response_class=HTMLResponse)
def runs_page(request: Request):
    return _render(request, "runs.html", "runs")
