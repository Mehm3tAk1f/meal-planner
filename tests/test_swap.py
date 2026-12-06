"""The meal swap, with a fake model in place of the real one. Nothing here touches the network."""

import json

import pytest

from mealplanner import swap
from mealplanner.models import Allergen, Diet, MealType, UserProfile
from mealplanner.swap import MealSwapper

GOOD = {
    "name": "Oats with apple and sunflower seeds",
    "ingredients": {"oats": 70, "soy_drink": 200, "apple": 100, "sunflower_seeds": 15},
    "steps": [
        "Put the oats and the soy drink in a pot.",
        "Cook the mixture on moderate heat for 5 minutes and mix it regularly.",
        "Cut the apple into thin pieces.",
        "Put the apple and the sunflower seeds on the oats.",
    ],
}


def changed(**fields) -> dict:
    return {**GOOD, **fields}


class FakeModel:
    """Gives the prepared answers in order and keeps every message it was sent."""

    def __init__(self, *answers):
        self.answers = [a if isinstance(a, str) else json.dumps(a) for a in answers]
        self.calls = []

    def __call__(self, messages):
        self.calls.append(list(messages))
        return self.answers[len(self.calls) - 1]


@pytest.fixture
def plan(planner):
    plan = planner.plan(UserProfile(budget_eur=60))
    assert plan.meals[0].meal is MealType.BREAKFAST
    return plan


def suggest(planner, plan, *answers, leave_out=frozenset()):
    model = FakeModel(*answers)
    return MealSwapper(planner, plan, model).suggest(0, frozenset(leave_out)), model


def test_a_good_answer_is_taken(planner, plan):
    result, model = suggest(planner, plan, GOOD)
    assert result.recipe.name == GOOD["name"]
    assert result.recipe.meal is MealType.BREAKFAST
    assert result.rejected == [] and len(model.calls) == 1


def test_numbers_from_the_model_are_ignored(planner, plan, ingredients):
    result, _ = suggest(planner, plan, changed(kcal=5, protein=90, price_eur=0.01))
    meal = planner.swap_meal(plan, 0, result.recipe).meals[0]
    expected = sum(ingredients[k].nutrition.kcal * g / 100 for k, g in meal.ingredients.items())
    assert meal.nutrition.kcal == pytest.approx(expected, abs=1)


def test_a_json_fence_is_fine(planner, plan):
    result, _ = suggest(planner, plan, "```json\n" + json.dumps(GOOD) + "\n```")
    assert result.recipe is not None


@pytest.mark.parametrize(
    "answer, problem",
    [
        ("Sure! Here is a recipe.", "not valid JSON"),
        ({"name": "Oats"}, "ingredients"),
        (changed(ingredients={"oats": 70, "quinoa": 80}), '"quinoa" is not an ingredient key'),
        (changed(ingredients={"oats": 70, "soy_drink": 5000}), "ingredients.soy_drink"),
        (changed(steps=["Simmer the oats, stirring."]), "Step 1"),
        (changed(ingredients={"oats": 10, "apple": 20}), "should be about"),
    ],
)
def test_bad_answers_are_turned_down(planner, plan, answer, problem):
    result, _ = suggest(planner, plan, answer, answer, answer)
    assert result.recipe is None
    assert len(result.rejected) == 3
    assert any(problem in p for p in result.rejected[0]), result.rejected[0]


def test_the_problems_go_back_to_the_model(planner, plan):
    bad = changed(ingredients={"oats": 70, "quinoa": 80})
    result, model = suggest(planner, plan, bad, GOOD)
    assert result.recipe is not None and len(result.rejected) == 1
    retry = model.calls[1][-1]["content"]
    assert "quinoa" in retry and "JSON" in retry


def test_diet_and_allergies_are_enforced(planner):
    plan = planner.plan(UserProfile(budget_eur=60, diet=Diet.VEGAN, allergens=frozenset({Allergen.PEANUTS})))
    for extra, why in [("milk", "diet"), ("peanut_butter", "allergies")]:
        answer = changed(ingredients={**GOOD["ingredients"], extra: 30})
        result, model = suggest(planner, plan, answer, answer, answer)
        assert result.recipe is None
        assert any(why in p for p in result.rejected[0])
        assert f"{extra}:" not in model.calls[0][0]["content"]  # it wasn't offered either


def test_ruled_out_ingredients_are_enforced(planner, plan):
    result, model = suggest(planner, plan, GOOD, GOOD, GOOD, leave_out={"apple"})
    assert result.recipe is None
    assert any("ruled out" in p for p in result.rejected[0])
    assert "Do not use" in model.calls[0][1]["content"]


def test_swap_redoes_the_shopping_list(planner, plan):
    recipe = suggest(planner, plan, GOOD)[0].recipe
    swapped = planner.swap_meal(plan, 0, recipe)
    assert swapped.meals[0].recipe_name == GOOD["name"]
    assert swapped.meals[1:] == plan.meals[1:]
    assert "sunflower_seeds" in {i.ingredient for i in swapped.shopping_list}
    assert swapped.total_cost_eur == round(sum(i.cost_eur for i in swapped.shopping_list), 2)
    assert any("was swapped for" in w for w in swapped.warnings)


def test_no_key_means_no_settings(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    assert swap.settings_from_env() is None
    monkeypatch.setenv("LLM_API_KEY", "abc")
    settings = swap.settings_from_env()
    assert settings.api_key == "abc" and "generativelanguage" in settings.base_url


def test_base_url_and_model_can_be_configured(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "abc")
    monkeypatch.setenv("LLM_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setenv("LLM_MODEL", "qwen3")
    settings = swap.settings_from_env()
    assert settings is not None
    assert settings.base_url == "http://localhost:11434/v1"
    assert settings.model == "qwen3"
