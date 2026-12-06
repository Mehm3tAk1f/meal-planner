from pathlib import Path

import streamlit as st

from .. import config
from ..catalog import list_price_files
from ..models import Allergen, Diet, Goal, UserProfile

def price_file_label(path: Path) -> str:
    if path == config.SAMPLE_PRICES_FILE:
        return "Sample prices"
    return "Scraped " + path.stem.removesuffix("_prices").replace("T", " ")


def form() -> tuple[UserProfile, Path | None, bool]:
    """Returns the profile, the chosen price file and whether the button was pressed."""
    with st.sidebar.form("profile", border=False):
        budget = st.number_input("Budget for the week (€)", min_value=10, max_value=300, value=50, step=5)
        goal = st.radio("Goal", list(Goal), format_func=lambda g: g.label)
        diet = st.selectbox("Diet", list(Diet), format_func=lambda d: d.label)
        allergens = st.multiselect("Allergies", list(Allergen), format_func=lambda a: a.label, placeholder="None")
        weight = st.number_input(
            "Your weight (kg)", min_value=35, max_value=200, value=70,
            help="Only used to estimate how much you should eat.",
        )
        stores = st.multiselect("Shops", list(config.STORES), default=list(config.STORES), format_func=config.STORES.get)
        pantry = st.checkbox("I have oil and soy sauce at home", value=True)
        files = list_price_files()
        prices = st.selectbox("Prices", files, format_func=price_file_label) if files else None
        pressed = st.form_submit_button("Plan my week", type="primary", width="stretch")

    profile = UserProfile(
        budget_eur=budget,
        diet=diet,
        goal=goal,
        allergens=frozenset(allergens),
        stores=tuple(stores),
        weight_kg=weight,
        has_pantry_staples=pantry,
    )
    return profile, prices, pressed
