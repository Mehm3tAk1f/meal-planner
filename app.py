import streamlit as st
from dotenv import load_dotenv

from mealplanner import config
from mealplanner.catalog import list_price_files
from mealplanner.planner import NoRecipesError, Planner
from mealplanner.refresh import price_age
from mealplanner.swap import settings_from_env
from mealplanner.ui import plan_view, prices_view, refresh_view, resources, saved_view, sidebar, swap_view

st.set_page_config(page_title="Meal planner", layout="wide")
resources.apply_style()
load_dotenv(config.PROJECT_ROOT / ".env")  # optional configuration for the meal swap feature

ingredients = resources.ingredients()
store = resources.plan_store()
profile, price_file, pressed = sidebar.form()

st.title("Meal planner")

newest = next(iter(list_price_files()), None)
refresher = resources.refresher()
refresh_view.banner(price_age(resources.prices(newest), newest) if newest else None, refresher)
if price_file is None:
    st.error("No price files in data/prices/. The README explains how to get some.")
    st.stop()
prices = resources.prices(price_file)
planner = Planner(ingredients, resources.recipes(), prices)

if pressed:
    try:
        plan = planner.plan(profile)
    except NoRecipesError as e:
        st.error(f"{e} Try loosening something.")
    except ValueError as e:
        st.error(str(e))
    else:
        st.session_state["plan_id"] = store.save(plan)

this_week, saved, price_list = st.tabs(["This week", "Saved plans", "Prices"])
with this_week:
    plan_id = st.session_state.get("plan_id")
    plan = None
    if plan_id is None:
        st.write("Set a budget on the left and press **Plan my week**. Plans are saved automatically.")
    else:
        try:
            plan = store.load(plan_id)
        except KeyError:
            del st.session_state["plan_id"]
            st.write("That plan was deleted.")
    if plan is not None:
        plan_view.show(plan, ingredients, key="current")
        swap_view.show(plan, plan_id, planner, store, ingredients, settings_from_env())
with saved:
    saved_view.show(store, ingredients)
with price_list:
    prices_view.show(prices, ingredients)
    refresh_view.refresh_button(refresher, key="refresh_prices_tab")
