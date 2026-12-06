from pathlib import Path

import streamlit as st

from .. import config
from ..catalog import PriceSnapshot, load_ingredients, load_prices, load_recipes
from ..models import Ingredient, Recipe
from ..refresh import PriceRefresher
from ..storage import PlanStore

CSS = Path(__file__).with_name("style.css")


def apply_style() -> None:
    st.html(f"<style>{CSS.read_text(encoding='utf-8')}</style>")


@st.cache_data
def ingredients() -> dict[str, Ingredient]:
    return load_ingredients()


@st.cache_data
def recipes() -> list[Recipe]:
    return load_recipes()


@st.cache_data
def _prices(path: str, modified: float) -> PriceSnapshot:
    return load_prices(Path(path))


def prices(path: Path) -> PriceSnapshot:
    # The modified time is part of the cache key, so a fresh scrape shows up without a restart.
    return _prices(str(path), path.stat().st_mtime)


def plan_store() -> PlanStore:
    # Cheap to open, and not caching it means deleting the .db file while the app runs is fine.
    return PlanStore(config.DEFAULT_DB_PATH)


@st.cache_resource
def refresher() -> PriceRefresher:
    return PriceRefresher()
