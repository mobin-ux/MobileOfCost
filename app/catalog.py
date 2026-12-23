"""iPhone model catalog (config/catalog.yaml)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from app.settings import get_settings
from app.textnorm import normalize


@dataclass(frozen=True)
class PhoneModel:
    key: str
    name: str
    name_fa: str
    year: int
    number: str  # "13", "x", "xs", "se", "air"
    variant: str | None  # None (base), pro, pro_max, plus, mini, e, max, 2020, 2022
    divar_slug: str | None
    storages: tuple[int, ...]
    order: int
    esim_only_us: bool = False
    upcoming: bool = False

    @property
    def tracked(self) -> bool:
        """Models without a Divar category (17e) are still found through the text search."""
        return self.divar_slug is not None or not self.upcoming

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "name": self.name,
            "name_fa": self.name_fa,
            "year": self.year,
            "divar_slug": self.divar_slug,
            "storages": list(self.storages),
            "order": self.order,
            "esim_only_us": self.esim_only_us,
            "upcoming": self.upcoming,
            "tracked": self.tracked,
        }


def _brand_id(value: str) -> str:
    """'اپل iPhone SE (2020)' and 'apple iphone se (2020)' → 'iphonese2020'."""
    return re.sub(r"[^a-z0-9]", "", normalize(value).replace("apple", ""))


class Catalog:
    def __init__(self, models: list[PhoneModel]):
        self.models = models
        self.by_key = {m.key: m for m in models}
        self.by_slug = {m.divar_slug: m for m in models if m.divar_slug}
        self._by_brand = {_brand_id(m.divar_slug): m for m in models if m.divar_slug}

    @classmethod
    def load(cls, path: Path) -> Catalog:
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        models: list[PhoneModel] = []
        for i, raw in enumerate(data["models"]):
            number, variant = raw["code"]
            models.append(
                PhoneModel(
                    key=raw["key"],
                    name=raw["name"],
                    name_fa=raw["name_fa"],
                    year=int(raw["year"]),
                    number=str(number).lower(),
                    variant=None if variant is None else str(variant).lower(),
                    divar_slug=raw.get("divar_slug"),
                    storages=tuple(int(s) for s in raw["storages"]),
                    order=i,
                    esim_only_us=bool(raw.get("esim_only_us", False)),
                    upcoming=bool(raw.get("upcoming", False)),
                )
            )
        keys = [m.key for m in models]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate model key in catalog")
        return cls(models)

    def tracked(self) -> list[PhoneModel]:
        """Models that have their own category page on Divar."""
        return [m for m in self.models if m.divar_slug]

    def by_brand_field(self, value: str | None) -> PhoneModel | None:
        """Model for Divar's «برند و مدل» field, or None if it is not one of ours."""
        return self._by_brand.get(_brand_id(value)) if value else None

    def get(self, key: str) -> PhoneModel | None:
        return self.by_key.get(key)

    def find(self, number: str, variant: str | None) -> PhoneModel | None:
        for m in self.models:
            if m.number == number and m.variant == variant:
                return m
        return None


@lru_cache
def get_catalog() -> Catalog:
    return Catalog.load(get_settings().config_dir / "catalog.yaml")
