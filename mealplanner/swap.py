"""Generate and validate meal swaps using an OpenAI-compatible chat API."""

import json
import os
import re
from dataclasses import dataclass, field
from typing import Annotated, Callable

from pydantic import BaseModel, Field, ValidationError

from . import ste
from .catalog import describe_recipe
from .models import Ingredient, MealPlan, PlannedMeal, Recipe
from .nutrition import meal_target, portion_for
from .planner import Planner

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
DEFAULT_MODEL = "gemini-3.8-flash"


def env_int(name: str, default: int, minimum: int = 1) -> int:
    try:
        value = int(os.environ.get(name, "").strip())
        return value if value >= minimum else default
    except (AttributeError, ValueError):
        return default


def env_float(name: str, default: float, minimum: float = 0) -> float:
    try:
        value = float(os.environ.get(name, "").strip())
        return value if value >= minimum else default
    except (AttributeError, ValueError):
        return default

Ask = Callable[[list[dict]], str]


@dataclass(frozen=True)
class LLMSettings:
    api_key: str
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL


def settings_from_env() -> LLMSettings | None:
    """None when LLM_API_KEY isn't set. app.py loads .env into the environment first."""
    key = os.environ.get("LLM_API_KEY", "").strip()
    if not key:
        return None
    return LLMSettings(
        api_key=key,
        base_url=os.environ.get("LLM_BASE_URL") or DEFAULT_BASE_URL,
        model=os.environ.get("LLM_MODEL") or DEFAULT_MODEL,
    )


def openai_chat(settings: LLMSettings) -> Ask:
    from openai import OpenAI  # imported here so the rest of the app never needs it

    timeout = env_float("LLM_TIMEOUT_SECONDS", 60, 1)
    max_retries = env_int("LLM_MAX_RETRIES", 1, 0)
    temperature = env_float("LLM_TEMPERATURE", 0.4)
    client = OpenAI(api_key=settings.api_key, base_url=settings.base_url, timeout=timeout, max_retries=max_retries)

    def ask(messages: list[dict]) -> str:
        response = client.chat.completions.create(model=settings.model, messages=messages, temperature=temperature)
        return response.choices[0].message.content or ""

    return ask


Grams = Annotated[float, Field(gt=0, le=600)]


class Suggestion(BaseModel):
    """What the model must send. Anything else it adds, such as its own calorie count, is ignored."""

    name: str = Field(min_length=3, max_length=60)
    ingredients: dict[str, Grams] = Field(min_length=2, max_length=10)
    steps: list[str] = Field(min_length=1, max_length=8)


@dataclass
class SwapResult:
    recipe: Recipe | None  # None when every answer was turned down
    rejected: list[list[str]] = field(default_factory=list)  # the problems with each answer turned down


class MealSwapper:
    def __init__(self, planner: Planner, plan: MealPlan, ask: Ask, attempts: int | None = None):
        self.planner = planner
        self.plan = plan
        self.profile = plan.profile
        self.ask = ask
        self.attempts = attempts if attempts is not None else env_int("LLM_ATTEMPTS", 3)
        self.products = planner.products_for(plan.profile)

    def suggest(self, index: int, leave_out: frozenset[str] = frozenset(), note: str = "") -> SwapResult:
        meal = self.plan.meals[index]
        messages = [
            {"role": "system", "content": self.instructions(meal, leave_out)},
            {"role": "user", "content": request(meal, leave_out, note, self.planner.ingredients)},
        ]
        result = SwapResult(recipe=None)
        for _ in range(self.attempts):
            answer = self.ask(messages)
            recipe, problems = self.check(answer, meal, leave_out)
            if not problems:
                result.recipe = recipe
                return result
            result.rejected.append(problems)
            messages += [
                {"role": "assistant", "content": answer},
                {"role": "user", "content": "That answer can't be used:\n- " + "\n- ".join(problems)
                 + "\nFix these and send the whole recipe as JSON again."},
            ]
        return result

    def allowed(self, leave_out: frozenset[str]) -> list[Ingredient]:
        """The ingredients the model is told it may use: the right diet, no allergens, on sale."""
        return [
            i for key, i in self.planner.ingredients.items()
            if key not in leave_out
            and self.profile.diet.allows(i.diet)
            and not i.allergens & self.profile.allergens
            and (key in self.products or not self.planner.needs_buying(key, self.profile))
        ]

    def check(self, answer: str, meal: PlannedMeal, leave_out: frozenset[str]) -> tuple[Recipe | None, list[str]]:
        try:
            suggestion = Suggestion.model_validate(parse_json(answer))
        except ValueError as e:  # json.JSONDecodeError and ValidationError are both ValueErrors
            return None, describe_error(e)

        allowed = {i.key for i in self.allowed(leave_out)}
        ingredients = self.planner.ingredients
        problems = []
        for key in suggestion.ingredients:
            if key not in ingredients:
                problems.append(f'"{key}" is not an ingredient key from the list.')
            elif key in leave_out:
                problems.append(f"{ingredients[key].name} was ruled out.")
            elif key not in allowed:
                problems.append(f"{ingredients[key].name} does not fit the diet, the allergies or the shops.")
        for number, step in enumerate(suggestion.steps, 1):
            problems += [f"Step {number}: {p}" for p in ste.check(step)]
        if suggestion.name.strip().lower() == meal.recipe_name.lower():
            problems.append("That is the meal being replaced.")
        if problems:
            return None, problems

        recipe = Recipe(
            key="ai_" + re.sub(r"[^a-z0-9]+", "_", suggestion.name.lower()).strip("_"),
            name=suggestion.name.strip(),
            meal=meal.meal,
            ingredients=suggestion.ingredients,
            steps=tuple(suggestion.steps),
        )
        kcal = describe_recipe(recipe, ingredients).nutrition.kcal
        target = meal_target(self.plan.targets, meal.meal).kcal
        portion = portion_for(kcal, target) if kcal > 0 else 1
        kcal_tolerance = env_float("LLM_KCAL_TOLERANCE", 0.35)
        if abs(kcal * portion - target) > kcal_tolerance * target:
            return None, [
                f"One portion has {kcal:.0f} kcal. Even at {portion:g} portions it comes to "
                f"{kcal * portion:.0f} kcal, and this meal should be about {target:.0f} kcal."
            ]
        return recipe, []

    def instructions(self, meal: PlannedMeal, leave_out: frozenset[str]) -> str:
        target = meal_target(self.plan.targets, meal.meal)
        vocab = ste.vocabulary()
        ingredient_list = "\n".join(f"{i.key}: {i.name} ({i.unit})" for i in self.allowed(leave_out))
        examples = "\n".join(f"- {s}" for s in example_steps(self.planner, meal))
        return f"""You suggest one recipe to replace a {meal.meal.value} in a weekly meal plan.
Answer with JSON only, in this shape:
{{"name": "short recipe name", "ingredients": {{"ingredient_key": grams}}, "steps": ["...", "..."]}}

Ingredients: use only these keys. Amounts are grams (ml for drinks and oil) for one portion.
{ingredient_list}

Aim for about {target.kcal:.0f} kcal and {target.protein:.0f} g of protein in one portion.

Steps: 2 to 6 steps in ASD-STE100 Simplified Technical English.
- Each sentence is one instruction that starts with a verb, has no more than 20 words and ends with a full stop.
- No words ending in -ing, no contractions, no semicolons.
- Use only these words, plus numbers and the food, tool and unit names below: {", ".join(sorted(vocab.words))}
- Food, tool and unit names: {", ".join(sorted(vocab.technical_nouns))}
- The only cooking verb is "cook". Some replacements: {"; ".join(f"{k} -> {v}" for k, v in vocab.instead.items())}

Steps from a recipe that passes:
{examples}"""


def request(meal: PlannedMeal, leave_out: frozenset[str], note: str, ingredients: dict[str, Ingredient]) -> str:
    current = ", ".join(ingredients[k].name if k in ingredients else k for k in meal.ingredients)
    text = f"Replace {meal.recipe_name} ({current}) with something different."
    if leave_out:
        text += " Do not use " + ", ".join(ingredients[k].name for k in sorted(leave_out)) + "."
    if note.strip():
        max_note = env_int("LLM_MAX_NOTE", 200)
        text += f" The person also says: {note.strip()[:max_note]}"
    return text


def example_steps(planner: Planner, meal: PlannedMeal) -> tuple[str, ...]:
    same_meal = [info.recipe for info in planner.recipes if info.recipe.meal == meal.meal and info.recipe.steps]
    return min(same_meal, key=lambda r: r.key).steps if same_meal else ()


def parse_json(answer: str):
    # Some models wrap JSON in a ```json fence even when told not to.
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", answer.strip())
    return json.loads(text)


def describe_error(e: ValueError) -> list[str]:
    if isinstance(e, ValidationError):
        return [f"{'.'.join(str(part) for part in err['loc']) or 'answer'}: {err['msg']}" for err in e.errors()]
    return [f"The answer is not valid JSON ({e})."]
