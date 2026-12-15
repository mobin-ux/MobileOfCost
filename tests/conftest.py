import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("POM_DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("POM_SCHEDULER_ENABLED", "false")


@pytest.fixture(scope="session")
def catalog():
    from app.catalog import Catalog

    return Catalog.load(ROOT / "config" / "catalog.yaml")


@pytest.fixture(scope="session")
def pcfg():
    from app.pricing.config import load_pricing_config

    return load_pricing_config(ROOT / "config" / "pricing.yaml")


@pytest.fixture(scope="session")
def ccfg():
    from app.calculator.engine import load_calculator_config

    return load_calculator_config(ROOT / "config" / "calculator.yaml")


@pytest.fixture()
def db():
    """Fresh in-memory database per test."""
    from app import db as dbmod

    dbmod.configure("sqlite:///:memory:")
    dbmod.init_db()
    session = dbmod.get_sessionmaker()()
    yield session
    session.close()
