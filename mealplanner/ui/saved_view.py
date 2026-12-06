import streamlit as st

from ..models import Ingredient
from ..storage import PlanStore, import_json
from . import plan_view


def show(store: PlanStore, ingredients: dict[str, Ingredient]) -> None:
    saved = store.all()
    if not saved:
        st.write("Nothing saved yet. Every plan you make ends up here.")
    else:
        labels = {p.id: f"{p.name}, {plan_view.euros(p.total_eur)}" for p in saved}
        ids = list(labels)
        current = st.session_state.get("plan_id")
        plan_id = st.selectbox("Plan", ids, index=ids.index(current) if current in ids else 0, format_func=labels.get)
        plan = store.load(plan_id)

        name_col, rename_col, delete_col = st.columns([4, 1, 1], vertical_alignment="bottom")
        new_name = name_col.text_input("Name", plan.name, key=f"name_{plan_id}")
        if rename_col.button("Rename", key=f"rename_{plan_id}", disabled=new_name == plan.name, width="stretch"):
            store.rename(plan_id, new_name)
            st.rerun()
        if delete_col.button("Delete", key=f"delete_{plan_id}", width="stretch"):
            store.delete(plan_id)
            if st.session_state.get("plan_id") == plan_id:
                del st.session_state["plan_id"]
            st.rerun()

        plan_view.show(plan, ingredients, key=f"saved_{plan_id}")

    st.divider()
    upload = st.file_uploader("Import a plan you exported earlier", type="json")
    if upload is not None and st.button("Import"):
        try:
            plan = import_json(upload.getvalue())
        except ValueError as e:
            st.error(str(e))
        else:
            st.session_state["plan_id"] = store.save(plan)
            st.rerun()
