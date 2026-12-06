from html import escape

import altair as alt
import pandas as pd
import streamlit as st

from .. import config
from ..models import Ingredient, MealPlan, MealType, ShoppingItem
from ..storage import export_json

MEAL_NAMES = {MealType.BREAKFAST: "Breakfast", MealType.LUNCH: "Lunch", MealType.DINNER: "Dinner"}
GREEN = "#2f5d46"


def amount(value: float, unit: str = "g") -> str:
    if value >= 1000:
        return f"{round(value / 1000, 2):g} {'l' if unit == 'ml' else 'kg'}"
    return f"{value:.0f} {unit}"


def euros(x: float) -> str:
    return f"€{x:.2f}"


def show(plan: MealPlan, ingredients: dict[str, Ingredient], key: str) -> None:
    summary(plan)
    st.subheader("The week")
    st.html(week_table(plan))

    st.subheader("Shopping list")
    shopping(plan, key)

    st.subheader("Recipes")
    recipes(plan, ingredients)

    st.subheader("Calories and protein")
    nutrition(plan)


def summary(plan: MealPlan) -> None:
    budget, total = plan.profile.budget_eur, plan.total_cost_eur
    if plan.within_budget:
        money = f"**{euros(total)}** for the week, {euros(budget - total)} under your {euros(budget)} budget."
    else:
        money = f"**{euros(total)}** for the week, {euros(total - budget)} over your {euros(budget)} budget."
    days = plan.daily_nutrition()
    kcal = sum(d.kcal for d in days) / len(days)
    protein = sum(d.protein for d in days) / len(days)
    st.markdown(
        f"{money}  \nAbout {kcal:,.0f} kcal and {protein:.0f} g of protein a day "
        f"(aiming for {plan.targets.kcal:,.0f} kcal and {plan.targets.protein:.0f} g)."
    )
    if plan.profile.allergens:
        names = ", ".join(sorted(a.label.lower() for a in plan.profile.allergens))
        st.warning(f"Leaving out {names}. {config.ALLERGY_WARNING}")
    for line in plan.warnings:
        st.caption(line)


def week_table(plan: MealPlan) -> str:
    cells = {(m.day, m.meal): escape(m.recipe_name) for m in plan.meals}
    head = "".join(f"<th>{name}</th>" for name in MEAL_NAMES.values())
    rows = "".join(
        f'<tr><td class="day">{day}</td>'
        + "".join(f"<td>{cells.get((i, meal), '')}</td>" for meal in MEAL_NAMES)
        + "</tr>"
        for i, day in enumerate(config.DAYS)
    )
    return f'<table class="week"><thead><tr><th></th>{head}</tr></thead><tbody>{rows}</tbody></table>'


def receipt(items: list[ShoppingItem]) -> str:
    rows = []
    for i in items:
        product = escape(i.product_name)
        if i.product_url:
            product = f'<a href="{escape(i.product_url)}" target="_blank">{product}</a>'
        size = amount(i.pack_g, i.unit)
        qty = f"{i.packs} × {size}" if i.packs > 1 else size
        rows.append(
            f'<tr><td>{escape(i.ingredient_name)}<span class="muted">{product}</span></td>'
            f'<td class="qty">{qty}</td><td class="eur">{euros(i.cost_eur)}</td></tr>'
        )
    total = sum(i.cost_eur for i in items)
    rows.append(f'<tr class="total"><td>Total</td><td></td><td class="eur">{euros(total)}</td></tr>')
    return f'<table class="receipt">{"".join(rows)}</table>'


def shopping(plan: MealPlan, key: str) -> None:
    by_store = {s: [i for i in plan.shopping_list if i.store == s] for s in plan.profile.stores}
    by_store = {s: items for s, items in by_store.items() if items}
    if not by_store:
        st.write("Nothing to buy.")
        return
    for column, (store, items) in zip(st.columns(len(by_store), gap="large"), by_store.items()):
        with column:
            st.markdown(f"**{config.STORES.get(store, store)}**")
            st.html(receipt(items))
    st.caption("Each item comes from whichever shop sells it cheapest. You'll have some of most packs left over.")

    csv = pd.DataFrame([i.model_dump() for i in plan.shopping_list]).to_csv(index=False)
    left, right, _ = st.columns([1, 1, 2])
    left.download_button("Shopping list (CSV)", csv, "shopping_list.csv", "text/csv", key=f"{key}_csv")
    right.download_button(
        "Whole plan (JSON)",
        export_json(plan),
        f"meal_plan_{plan.created_at[:10]}.json",
        "application/json",
        key=f"{key}_json",
    )


def recipes(plan: MealPlan, ingredients: dict[str, Ingredient]) -> None:
    def line(key: str, value: float) -> str:
        value = max(5, round(value / 5) * 5)  # nobody weighs out 262 g of mushrooms
        known = ingredients.get(key)
        return f"- {amount(value, known.unit)} {known.name.lower()}" if known else f"- {value} g {key}"

    st.caption(
        "The steps are written in Simplified Technical English (ASD-STE100, Issue 9): "
        "one instruction in each sentence, no more than 20 words, approved words only."
    )
    st.markdown(f"**WARNING:** {config.BURN_WARNING}")
    for i, day in enumerate(config.DAYS):
        with st.expander(day):
            for m in (m for m in plan.meals if m.day == i):
                st.markdown(f"**{MEAL_NAMES[m.meal]}: {m.recipe_name}**")
                n = m.nutrition
                size = "" if m.portion == 1 else f", {m.portion:g}× the basic recipe"
                st.caption(f"{n.kcal:.0f} kcal, {n.protein:.0f} g protein, {n.fiber:.0f} g fibre{size}")
                needed = "\n".join(line(k, g) for k, g in m.ingredients.items())
                steps = "\n".join(f"{num}. {step}" for num, step in enumerate(m.steps, 1))
                st.markdown(f"{needed}\n\n{steps}")


def nutrition(plan: MealPlan) -> None:
    days = plan.daily_nutrition()
    df = pd.DataFrame(
        {
            "day": [d[:3] for d in config.DAYS[: len(days)]],
            "kcal": [d.kcal for d in days],
            "protein": [d.protein for d in days],
        }
    )
    left, right = st.columns(2, gap="large")
    left.altair_chart(bar_with_target(df, "kcal", plan.targets.kcal, "kcal"), width="stretch")
    right.altair_chart(bar_with_target(df, "protein", plan.targets.protein, "protein (g)"), width="stretch")
    st.caption(
        "The dashed line is the target, a rough estimate from your weight and goal, not dietary advice. "
        "Nutrition uses typical values per ingredient, not the exact products."
    )


def bar_with_target(df: pd.DataFrame, column: str, target: float, title: str) -> alt.LayerChart:
    bars = (
        alt.Chart(df)
        .mark_bar(color=GREEN, size=26)
        .encode(
            x=alt.X("day:N", sort=None, title=None, axis=alt.Axis(labelAngle=0)),
            y=alt.Y(f"{column}:Q", title=title),
            tooltip=["day", column],
        )
    )
    line = (
        alt.Chart(pd.DataFrame({column: [target]}))
        .mark_rule(color="#1d1f1c", strokeDash=[4, 3])
        .encode(y=f"{column}:Q")
    )
    return (bars + line).properties(height=220)
