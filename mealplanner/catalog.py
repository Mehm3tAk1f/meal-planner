import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from . import config
from .models import Allergen, Diet, Ingredient, Nutrition, Product, Recipe


def load_ingredients(path: Path = config.INGREDIENTS_FILE) -> dict[str, Ingredient]:
    items = json.loads(path.read_text(encoding="utf-8"))
    return {d["key"]: Ingredient.model_validate(d) for d in items}


def load_recipes(path: Path = config.RECIPES_FILE) -> list[Recipe]:
    return [Recipe.model_validate(d) for d in json.loads(path.read_text(encoding="utf-8"))]


class PriceSnapshot(BaseModel):
    scraped_at: str = ""
    is_sample: bool = False
    note: str = ""
    products: list[Product]
    source: str = ""  # file name, filled in when loading

    def for_ingredient(self, key: str, stores) -> list[Product]:
        return [p for p in self.products if p.ingredient == key and p.store in stores]


def load_prices(path: Path) -> PriceSnapshot:
    snapshot = PriceSnapshot.model_validate_json(path.read_text(encoding="utf-8"))
    return snapshot.model_copy(update={"source": path.name})


def list_price_files(prices_dir: Path | None = None) -> list[Path]:
    """Scraped snapshots, newest first, then the bundled sample."""
    prices_dir = prices_dir or config.PRICES_DIR
    sample = config.SAMPLE_PRICES_FILE
    scraped = sorted((p for p in prices_dir.glob("*.json") if p.name != sample.name), reverse=True)
    return scraped + ([sample] if sample.exists() else [])


@dataclass(frozen=True)
class RecipeInfo:
    recipe: Recipe
    diet: Diet
    allergens: frozenset[Allergen]
    nutrition: Nutrition  # one standard portion


def describe_recipe(recipe: Recipe, ingredients: dict[str, Ingredient]) -> RecipeInfo:
    unknown = [k for k in recipe.ingredients if k not in ingredients]
    if unknown:
        raise KeyError(f"{recipe.key} uses unknown ingredients: {', '.join(unknown)}")
    used = [ingredients[k] for k in recipe.ingredients]
    # A recipe is only as permissive as its least permissive ingredient.
    diet = min((i.diet for i in used), key=list(Diet).index)
    nutrition = Nutrition()
    for key, grams in recipe.ingredients.items():
        nutrition += ingredients[key].nutrition.scaled(grams / 100)
    return RecipeInfo(recipe, diet, frozenset().union(*(i.allergens for i in used)), nutrition)
