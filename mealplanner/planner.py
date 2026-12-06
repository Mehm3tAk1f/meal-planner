"""Weekly meal planner.

Fills the 21 meal slots one by one. Each recipe is scored as

    nutrition score - cost weight * extra cost - penalty for repeats

where "extra cost" counts whole packs: if Monday's chicken came in a 500 g pack
and only 150 g got used, Wednesday's chicken costs nothing extra. That pass runs
for a range of cost weights and the best plan under budget wins. If none fits,
recipes may repeat more often, and as a last resort single meals are swapped
for cheaper ones until the plan fits or nothing cheaper is left.

Same input, same plan: ties are broken by recipe key.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from . import config
from .catalog import PriceSnapshot, RecipeInfo, describe_recipe
from .models import Ingredient, MealPlan, MealType, PlannedMeal, Product, Recipe, ShoppingItem, UserProfile
from .nutrition import daily_targets, meal_score, meal_target, portion_for

MEALS = [MealType.BREAKFAST, MealType.LUNCH, MealType.DINNER]
COST_WEIGHTS = [0, 0.15, 0.3, 0.5, 0.8, 1.2, 2, 3.5, 6]
REPEAT_LIMITS = [2, 3, 4]  # times one recipe may appear in a week, relaxed when money is tight
REPEAT_PENALTY = 0.15
SAME_AS_YESTERDAY_PENALTY = 0.1


class NoRecipesError(ValueError):
    pass


@dataclass
class Candidate:
    info: RecipeInfo
    portion: float
    grams: dict[str, float]
    score: float

    @property
    def key(self) -> str:
        return self.info.recipe.key

    @property
    def meal(self) -> MealType:
        return self.info.recipe.meal


def cheapest_option(options: list[Product], grams: float) -> tuple[Product, int, float]:
    """The single product that covers `grams` for the least money: (product, packs, cost)."""

    def packs(p: Product) -> int:
        return max(1, math.ceil(grams / p.pack_g - 1e-9))

    def rank(p: Product):
        # cheapest first, then least waste, then a fixed order so ties are stable
        return round(packs(p) * p.price_eur, 2), packs(p) * p.pack_g, p.store, p.product_id

    best = min(options, key=rank)
    return best, packs(best), round(packs(best) * best.price_eur, 2)


def week_quality(week: list[Candidate]) -> float:
    uses = Counter(c.key for c in week)
    return sum(c.score for c in week) - sum(REPEAT_PENALTY * n * (n - 1) / 2 for n in uses.values())


def scale_step(step: str, portion: float) -> str:
    """Steps are written for the basic recipe. Water in ml grows with the portion,
    rounded to 10 ml. Times, spoons and eggs stay as written."""
    if portion == 1:
        return step
    return re.sub(r"\b(\d+) ml\b", lambda m: f"{round(int(m[1]) * portion, -1):.0f} ml", step)


def total_grams(week: list[Candidate]) -> dict[str, float]:
    grams: Counter[str] = Counter()
    for c in week:
        grams.update(c.grams)
    return {k: round(g, 1) for k, g in grams.items()}


class Planner:
    def __init__(
        self, ingredients: dict[str, Ingredient], recipes: list[Recipe], prices: PriceSnapshot, days: int = 7
    ):
        self.ingredients = ingredients
        self.recipes = [describe_recipe(r, ingredients) for r in recipes]
        self.prices = prices
        self.days = days

    def plan(self, profile: UserProfile) -> MealPlan:
        if not profile.stores:
            raise ValueError("Pick at least one store.")
        products = self.products_for(profile)
        candidates = self.candidates(profile, products)

        best, cheapest = None, None
        for limit in REPEAT_LIMITS:
            for weight in COST_WEIGHTS:
                week = self._fill_week(candidates, products, profile, weight, limit)
                cost = self._cost(week, products, profile)
                if cost <= profile.budget_eur and (best is None or week_quality(week) > week_quality(best)):
                    best = week
                if cheapest is None or cost < cheapest[0]:
                    cheapest = (cost, week)
            if best:
                break

        warnings = []
        if best is None:
            best = self._swap_for_cheaper(cheapest[1], candidates, products, profile, REPEAT_LIMITS[-1])
            cost = self._cost(best, products, profile)
            if cost > profile.budget_eur:
                warnings.append(
                    f"The cheapest week the planner found costs €{cost:.2f}, "
                    f"which is more than your €{profile.budget_eur:.2f}."
                )
        most_repeats = max(Counter(c.key for c in best).values())
        if most_repeats > REPEAT_LIMITS[0]:
            warnings.append(f"To stay on budget, some meals come up {most_repeats} times this week.")
        if self.prices.is_sample:
            warnings.append("These are sample prices, not today's.")

        return MealPlan(
            created_at=datetime.now().isoformat(timespec="seconds"),
            profile=profile,
            targets=daily_targets(profile.goal, profile.weight_kg),
            prices_source=self.prices.source,
            prices_date=self.prices.scraped_at,
            warnings=warnings,
            meals=[self._planned_meal(i, c) for i, c in enumerate(best)],
            shopping_list=self.shopping_list(total_grams(best), profile, products),
        )

    def swap_meal(self, plan: MealPlan, index: int, recipe: Recipe) -> MealPlan:
        """A copy of `plan` with one meal replaced, sized like any other meal, and the shopping list redone.
        Prices come from this planner's price file, which may be newer than the plan's."""
        info = describe_recipe(recipe, self.ingredients)
        target = meal_target(plan.targets, recipe.meal)
        portion = portion_for(info.nutrition.kcal, target.kcal)
        grams = {k: round(g * portion, 1) for k, g in recipe.ingredients.items()}
        new = Candidate(info, portion, grams, meal_score(info.nutrition.scaled(portion), target, plan.profile.goal))

        meals = list(plan.meals)
        old = meals[index]
        meals[index] = self._planned_meal(index, new)
        needed: Counter[str] = Counter()
        for m in meals:
            needed.update(m.ingredients)

        warnings = [w for w in plan.warnings if " was swapped for " in w]
        warnings.append(f"{config.DAYS[old.day]} {old.meal.value}: {old.recipe_name} was swapped for {recipe.name}.")
        if self.prices.is_sample:
            warnings.append("These are sample prices, not today's.")
        return plan.model_copy(
            update={
                "name": "",
                "created_at": "",
                "prices_source": self.prices.source,
                "prices_date": self.prices.scraped_at,
                "warnings": warnings,
                "meals": meals,
                "shopping_list": self.shopping_list(
                    {k: round(g, 1) for k, g in needed.items()}, plan.profile, self.products_for(plan.profile)
                ),
            }
        )

    def products_for(self, profile: UserProfile) -> dict[str, list[Product]]:
        """Products per ingredient in the chosen stores, minus any listing the user's allergens."""
        found: dict[str, list[Product]] = {}
        for key in self.ingredients:
            options = [
                p
                for p in self.prices.for_ingredient(key, profile.stores)
                if p.pack_g > 0 and p.price_eur > 0 and not (p.allergens & profile.allergens)
            ]
            if options:
                found[key] = options
        return found

    def needs_buying(self, ingredient: str, profile: UserProfile) -> bool:
        return not (profile.has_pantry_staples and self.ingredients[ingredient].pantry)

    def candidates(self, profile: UserProfile, products: dict[str, list[Product]]) -> dict[MealType, list[Candidate]]:
        daily = daily_targets(profile.goal, profile.weight_kg)
        by_meal: dict[MealType, list[Candidate]] = {m: [] for m in MEALS}
        for info in self.recipes:
            if not profile.diet.allows(info.diet) or info.allergens & profile.allergens:
                continue
            if any(k not in products and self.needs_buying(k, profile) for k in info.recipe.ingredients):
                continue
            target = meal_target(daily, info.recipe.meal)
            portion = portion_for(info.nutrition.kcal, target.kcal)
            grams = {k: round(g * portion, 1) for k, g in info.recipe.ingredients.items()}
            score = meal_score(info.nutrition.scaled(portion), target, profile.goal)
            by_meal[info.recipe.meal].append(Candidate(info, portion, grams, score))

        for meal, options in by_meal.items():
            if not options:
                raise NoRecipesError(f"No {meal.value} recipes fit this diet, these allergies and these stores.")
            options.sort(key=lambda c: c.key)
        return by_meal

    def shopping_list(
        self, grams: dict[str, float], profile: UserProfile, products: dict[str, list[Product]]
    ) -> list[ShoppingItem]:
        items = []
        for key, needed in grams.items():
            if not self.needs_buying(key, profile) or key not in products:
                continue
            product, packs, _ = cheapest_option(products[key], needed)
            items.append(
                ShoppingItem(
                    store=product.store,
                    ingredient=key,
                    ingredient_name=self.ingredients[key].name,
                    product_name=product.name,
                    product_url=product.url,
                    unit=self.ingredients[key].unit,
                    packs=packs,
                    pack_g=product.pack_g,
                    pack_price_eur=product.price_eur,
                    needed_g=needed,
                )
            )
        # Roughly the order you walk a shop in.
        return sorted(items, key=lambda i: (i.store, self.ingredients[i.ingredient].category, i.ingredient_name))

    def _ingredient_cost(self, products, key: str, grams: float) -> float:
        if grams <= 0 or key not in products:
            return 0.0
        return cheapest_option(products[key], grams)[2]

    def _cost(self, week: list[Candidate], products, profile: UserProfile) -> float:
        grams = total_grams(week)
        return round(
            sum(self._ingredient_cost(products, k, g) for k, g in grams.items() if self.needs_buying(k, profile)), 2
        )

    def _fill_week(self, candidates, products, profile: UserProfile, cost_weight: float, limit: int):
        # Scale the weight by the budget per meal so it means the same at €30 and €80.
        per_meal_budget = max(profile.budget_eur / (self.days * len(MEALS)), 0.01)
        lam = cost_weight / per_meal_budget
        bought: dict[str, float] = {}
        uses: Counter[str] = Counter()
        week: list[Candidate] = []

        for day in range(self.days):
            for meal in MEALS:
                options = candidates[meal]
                max_uses = max(limit, math.ceil(self.days / len(options)))
                yesterday = week[-len(MEALS)].key if day else None
                best, best_value = None, -math.inf
                for c in options:
                    if uses[c.key] >= max_uses:
                        continue
                    extra = sum(
                        self._ingredient_cost(products, k, bought.get(k, 0) + g)
                        - self._ingredient_cost(products, k, bought.get(k, 0))
                        for k, g in c.grams.items()
                        if self.needs_buying(k, profile)
                    )
                    value = c.score - lam * extra - REPEAT_PENALTY * uses[c.key]
                    if c.key == yesterday:
                        value -= SAME_AS_YESTERDAY_PENALTY
                    if value > best_value + 1e-12:
                        best, best_value = c, value
                week.append(best)
                uses[best.key] += 1
                for k, g in best.grams.items():
                    bought[k] = bought.get(k, 0) + g
        return week

    def _swap_for_cheaper(self, week, candidates, products, profile: UserProfile, limit: int):
        """Swap one meal at a time, always the swap that saves most per bit of quality lost."""
        week = list(week)
        cost = self._cost(week, products, profile)
        while cost > profile.budget_eur:
            quality = week_quality(week)
            uses = Counter(c.key for c in week)
            best = None
            for i, current in enumerate(week):
                options = candidates[current.meal]
                max_uses = max(limit, math.ceil(self.days / len(options)))
                for alt in options:
                    if alt.key == current.key or uses[alt.key] >= max_uses:
                        continue
                    trial = week[:i] + [alt] + week[i + 1 :]
                    saving = cost - self._cost(trial, products, profile)
                    if saving < 0.01:
                        continue
                    ratio = saving / (max(quality - week_quality(trial), 0) + 0.05)
                    if best is None or ratio > best[0] + 1e-12:
                        best = (ratio, trial, cost - saving)
            if best is None:
                break
            _, week, cost = best
        return week

    def _planned_meal(self, index: int, c: Candidate) -> PlannedMeal:
        return PlannedMeal(
            day=index // len(MEALS),
            meal=c.meal,
            recipe_key=c.key,
            recipe_name=c.info.recipe.name,
            portion=c.portion,
            nutrition=c.info.nutrition.scaled(c.portion),
            ingredients=c.grams,
            steps=[scale_step(step, c.portion) for step in c.info.recipe.steps],
        )
