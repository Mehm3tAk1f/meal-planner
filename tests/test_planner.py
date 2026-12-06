from collections import Counter

import pytest

from mealplanner.catalog import describe_recipe
from mealplanner.models import Allergen, Diet, Goal, MealType, UserProfile
from mealplanner.planner import NoRecipesError, cheapest_option, scale_step


def test_three_meals_a_day_for_a_week(planner):
    plan = planner.plan(UserProfile(budget_eur=60))
    assert len(plan.meals) == 21
    assert [m.meal for m in plan.meals[:3]] == [MealType.BREAKFAST, MealType.LUNCH, MealType.DINNER]
    assert {m.day for m in plan.meals} == set(range(7))


def test_same_input_same_plan(planner):
    profile = UserProfile(budget_eur=45, goal=Goal.BUILD_MUSCLE)
    first, second = planner.plan(profile), planner.plan(profile)
    assert [m.recipe_key for m in first.meals] == [m.recipe_key for m in second.meals]


@pytest.mark.parametrize("budget", [40, 50, 70])
def test_stays_within_a_reachable_budget(planner, budget):
    plan = planner.plan(UserProfile(budget_eur=budget))
    assert plan.total_cost_eur <= budget


def test_says_so_when_the_budget_is_too_low(planner):
    plan = planner.plan(UserProfile(budget_eur=10))
    assert not plan.within_budget
    assert any("more than your €10.00" in w for w in plan.warnings)


def test_more_money_means_at_least_as_much_variety(planner):
    tight = planner.plan(UserProfile(budget_eur=40))
    loose = planner.plan(UserProfile(budget_eur=80))
    assert len({m.recipe_key for m in loose.meals}) >= len({m.recipe_key for m in tight.meals})


@pytest.mark.parametrize("diet", list(Diet))
def test_respects_diet(planner, ingredients, recipes, diet):
    info = {r.key: describe_recipe(r, ingredients) for r in recipes}
    for meal in planner.plan(UserProfile(budget_eur=60, diet=diet)).meals:
        assert diet.allows(info[meal.recipe_key].diet), meal.recipe_name


def test_leaves_out_allergens(planner, ingredients):
    allergies = frozenset({Allergen.GLUTEN, Allergen.MILK, Allergen.PEANUTS})
    for meal in planner.plan(UserProfile(budget_eur=60, allergens=allergies)).meals:
        for key in meal.ingredients:
            assert not ingredients[key].allergens & allergies, (meal.recipe_name, key)


def test_gives_up_clearly_when_nothing_fits(planner):
    with pytest.raises(NoRecipesError):
        planner.plan(UserProfile(budget_eur=60, diet=Diet.VEGAN, allergens=frozenset(Allergen)))


def test_muscle_goal_means_more_protein(planner):
    def protein_per_day(goal):
        return sum(d.protein for d in planner.plan(UserProfile(budget_eur=80, goal=goal)).daily_nutrition()) / 7

    assert protein_per_day(Goal.BUILD_MUSCLE) > protein_per_day(Goal.HEALTHY)


def test_one_shop_only(planner):
    plan = planner.plan(UserProfile(budget_eur=60, stores=("rimi",)))
    assert {i.store for i in plan.shopping_list} == {"rimi"}


def test_shopping_list_covers_what_the_recipes_need(planner):
    plan = planner.plan(UserProfile(budget_eur=60, has_pantry_staples=False))
    needed = Counter()
    for meal in plan.meals:
        needed.update(meal.ingredients)
    bought = {i.ingredient: i.packs * i.pack_g for i in plan.shopping_list}
    for key, grams in needed.items():
        assert bought[key] >= grams - 0.5, key
    assert "oil" in bought


def test_pantry_staples_are_not_bought(planner):
    plan = planner.plan(UserProfile(budget_eur=60))
    assert "oil" not in {i.ingredient for i in plan.shopping_list}


def test_cheapest_option_can_be_a_bigger_pack(sample_prices):
    options = sample_prices.for_ingredient("chicken_breast", ["maxima", "rimi"])
    product, packs, cost = cheapest_option(options, 900)
    assert (product.store, product.pack_g, packs, cost) == ("rimi", 1000, 1, 5.69)


def test_flags_sample_prices(planner):
    assert any("sample prices" in w for w in planner.plan(UserProfile(budget_eur=60)).warnings)


def test_water_in_the_steps_follows_the_portion():
    assert scale_step("Add the tomatoes and 400 ml of water.", 1.5) == "Add the tomatoes and 600 ml of water."
    assert scale_step("Cook the soup on low heat for 20 minutes.", 1.5) == "Cook the soup on low heat for 20 minutes."
