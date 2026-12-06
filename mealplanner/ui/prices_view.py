import pandas as pd
import streamlit as st

from .. import config
from ..catalog import PriceSnapshot
from ..models import Ingredient


def show(snapshot: PriceSnapshot, ingredients: dict[str, Ingredient]) -> None:
    if snapshot.is_sample:
        st.write(
            "These are made-up sample prices so the app works straight after cloning. "
            "Press **Refresh prices** below, or run `python -m mealplanner.scrapers`, to get real ones (see the README)."
        )
    else:
        st.write(f"Scraped {snapshot.scraped_at[:16].replace('T', ' ')} ({snapshot.source}).")

    if not snapshot.products:
        st.write("This file has no products.")
        return

    def name(key: str) -> str:
        return ingredients[key].name if key in ingredients else key

    df = pd.DataFrame(
        {
            "Ingredient": name(p.ingredient),
            "Shop": config.STORES.get(p.store, p.store),
            "Product": p.name,
            "Pack (g)": p.pack_g,
            "Price (€)": p.price_eur,
            "€ per kg": p.price_per_kg,
            "Link": p.url or None,
        }
        for p in snapshot.products
    )
    if df["Link"].isna().all():
        df = df.drop(columns="Link")
    st.dataframe(
        df.sort_values(["Ingredient", "€ per kg"]),
        hide_index=True,
        width="stretch",
        column_config={
            "Link": st.column_config.LinkColumn(display_text="open"),
            "Price (€)": st.column_config.NumberColumn(format="%.2f"),
            "€ per kg": st.column_config.NumberColumn(format="%.2f"),
        },
    )

    missing = [
        f"{ing.name} ({label})"
        for ing in ingredients.values()
        for store, label in config.STORES.items()
        if not snapshot.for_ingredient(ing.key, [store])
    ]
    if missing:
        st.caption("No price for: " + ", ".join(missing))
