import streamlit as st

from .. import config
from ..models import Ingredient, MealPlan
from ..planner import Planner
from ..storage import PlanStore
from ..swap import LLMSettings, MealSwapper, SwapResult, openai_chat
from .plan_view import MEAL_NAMES, amount, euros

NOT_CONFIGURED = "LLM key is not configured. Add LLM_API_KEY to the .env file (see .env.example) and restart the app."


def show(
    plan: MealPlan,
    plan_id: int,
    planner: Planner,
    store: PlanStore,
    ingredients: dict[str, Ingredient],
    settings: LLMSettings | None,
) -> None:
    st.subheader("Swap a meal")
    labels = {i: f"{config.DAYS[m.day]} {MEAL_NAMES[m.meal].lower()}: {m.recipe_name}" for i, m in enumerate(plan.meals)}
    with st.form("swap", border=False):
        index = st.selectbox("Meal", list(labels), format_func=labels.get)
        leave_out = st.multiselect(
            "Leave out", sorted(ingredients, key=lambda k: ingredients[k].name),
            format_func=lambda k: ingredients[k].name, placeholder="Nothing",
        )
        note = st.text_input("Anything else?", placeholder="Something quicker, no oven", max_chars=200)
        asked = st.form_submit_button("Suggest a swap", disabled=settings is None)
    if settings is None:
        st.caption(NOT_CONFIGURED)
        return
    st.caption(
        f"A language model ({settings.model}) suggests the recipe. The app checks its ingredients, "
        "diet, allergies and steps, and works out calories and cost itself."
    )

    if asked:
        with st.spinner("Asking the model"):
            try:
                result = MealSwapper(planner, plan, openai_chat(settings)).suggest(index, frozenset(leave_out), note)
            except Exception as e:  # network, wrong key, rate limit: the openai package raises several kinds
                st.error(f"No answer from the model: {e}")
                return
        st.session_state["swap_suggestion"] = (plan_id, index, result)

    pending = st.session_state.get("swap_suggestion")
    if pending and pending[0] == plan_id:
        suggestion(plan, pending[1], pending[2], planner, store, ingredients)


def suggestion(
    plan: MealPlan, index: int, result: SwapResult, planner: Planner, store: PlanStore,
    ingredients: dict[str, Ingredient],
) -> None:
    if result.recipe is None:
        st.error(f"None of the model's {len(result.rejected)} answers passed the checks, so nothing changed.")
        for number, problems in enumerate(result.rejected, 1):
            st.markdown(f"Answer {number}:\n" + "\n".join(f"- {p}" for p in problems))
        return

    swapped = planner.swap_meal(plan, index, result.recipe)
    meal = swapped.meals[index]
    n = meal.nutrition
    st.markdown(f"**{meal.recipe_name}** instead of {plan.meals[index].recipe_name}")
    st.caption(f"{n.kcal:.0f} kcal, {n.protein:.0f} g protein, {n.fiber:.0f} g fibre, {meal.portion:g}× the recipe")
    needed = "\n".join(f"- {amount(g, ingredients[k].unit)} {ingredients[k].name.lower()}" for k, g in meal.ingredients.items())
    steps = "\n".join(f"{num}. {step}" for num, step in enumerate(meal.steps, 1))
    st.markdown(f"{needed}\n\n{steps}")
    st.write(f"The week would cost {euros(swapped.total_cost_eur)} instead of {euros(plan.total_cost_eur)}.")
    if result.rejected:
        st.caption(f"The model needed {len(result.rejected) + 1} tries. Earlier answers broke: "
                   + " ".join(p for problems in result.rejected for p in problems[:1]))

    keep, drop, _ = st.columns([1, 1, 3])
    if keep.button("Use this swap", type="primary", width="stretch"):
        st.session_state["plan_id"] = store.save(swapped)
        del st.session_state["swap_suggestion"]
        st.rerun()
    if drop.button("Discard", width="stretch"):
        del st.session_state["swap_suggestion"]
        st.rerun()
