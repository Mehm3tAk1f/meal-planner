from mealplanner import config
from mealplanner.catalog import describe_recipe
from mealplanner.models import Diet, MealType


def test_recipes_only_use_known_ingredients(recipes, ingredients):
    for recipe in recipes:
        describe_recipe(recipe, ingredients)


def test_recipe_keys_are_unique(recipes):
    keys = [r.key for r in recipes]
    assert len(keys) == len(set(keys))


def test_sample_prices_cover_every_ingredient_in_both_shops(ingredients, sample_prices):
    for key in ingredients:
        for store in config.STORES:
            assert sample_prices.for_ingredient(key, [store]), f"{key} has no price at {store}"


def test_every_diet_has_something_for_every_meal(recipes, ingredients):
    infos = [describe_recipe(r, ingredients) for r in recipes]
    for diet in Diet:
        for meal in MealType:
            assert any(i.recipe.meal is meal and diet.allows(i.diet) for i in infos), (diet, meal)


def test_recipe_diet_and_allergens_come_from_ingredients(recipes, ingredients):
    info = {r.key: describe_recipe(r, ingredients) for r in recipes}
    assert info["bolognese"].diet is Diet.OMNIVORE
    assert info["tofu_stirfry"].diet is Diet.VEGAN
    assert {a.value for a in info["oat_banana_pb"].allergens} == {"gluten", "milk", "peanuts"}
