from pathlib import Path

import pytest

from mealplanner import config
from mealplanner.catalog import load_ingredients, load_prices, load_recipes
from mealplanner.planner import Planner


@pytest.fixture(scope="session")
def ingredients():
    return load_ingredients()


@pytest.fixture(scope="session")
def recipes():
    return load_recipes()


@pytest.fixture(scope="session")
def sample_prices():
    return load_prices(config.SAMPLE_PRICES_FILE)


@pytest.fixture
def planner(ingredients, recipes, sample_prices):
    return Planner(ingredients, recipes, sample_prices)


@pytest.fixture
def page():
    """Read a saved page from tests/fixtures."""
    folder = Path(__file__).parent / "fixtures"
    return lambda name: (folder / name).read_text(encoding="utf-8")
