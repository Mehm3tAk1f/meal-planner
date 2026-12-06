"""Daily targets and meal scoring. Rough per-kg rules of thumb, not dietary advice."""

from .models import Goal, MealType, Nutrition

KCAL_PER_KG = {Goal.HEALTHY: 30, Goal.BUILD_MUSCLE: 36, Goal.LOSE_WEIGHT: 24}
PROTEIN_PER_KG = {Goal.HEALTHY: 1.0, Goal.BUILD_MUSCLE: 1.8, Goal.LOSE_WEIGHT: 1.5}
FIBER_PER_DAY = 30

MEAL_SHARE = {MealType.BREAKFAST: 0.25, MealType.LUNCH: 0.35, MealType.DINNER: 0.40}

# (protein, calories, fibre) weights in the meal score
WEIGHTS = {
    Goal.HEALTHY: (0.30, 0.30, 0.40),
    Goal.BUILD_MUSCLE: (0.55, 0.30, 0.15),
    Goal.LOSE_WEIGHT: (0.40, 0.35, 0.25),
}

MIN_PORTION, MAX_PORTION = 0.75, 1.75


def daily_targets(goal: Goal, weight_kg: float) -> Nutrition:
    return Nutrition(
        kcal=round(KCAL_PER_KG[goal] * weight_kg),
        protein=round(PROTEIN_PER_KG[goal] * weight_kg),
        fiber=FIBER_PER_DAY,
    )


def meal_target(daily: Nutrition, meal: MealType) -> Nutrition:
    return daily.scaled(MEAL_SHARE[meal])


def portion_for(recipe_kcal: float, target_kcal: float) -> float:

    raw = round(target_kcal / recipe_kcal * 4) / 4
    return min(MAX_PORTION, max(MIN_PORTION, raw))


def meal_score(n: Nutrition, target: Nutrition, goal: Goal) -> float:
    protein = min(n.protein / target.protein, 1.25)
    kcal = max(0.0, 1 - abs(n.kcal - target.kcal) / target.kcal)
    if goal is Goal.LOSE_WEIGHT and n.kcal > target.kcal:
        kcal -= 0.5 * (n.kcal - target.kcal) / target.kcal  # overshooting hurts more when cutting
    fiber = min(n.fiber / target.fiber, 1.25)
    wp, wk, wf = WEIGHTS[goal]
    return round(wp * protein + wk * kcal + wf * fiber, 4)
