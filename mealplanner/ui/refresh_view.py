"""The "Prices are X days old" banner, the Refresh prices button and the progress bar."""

import streamlit as st

from ..refresh import PriceAge, PriceRefresher, Status

REFRESH_LABEL = "Refresh prices"


def banner(age: PriceAge | None, refresher: PriceRefresher) -> None:
    """Shown at the top of the page. Says nothing when the prices are fresh and nothing is happening."""
    state = refresher.state()
    if state.status is Status.RUNNING:
        _progress(refresher)
    elif state.status is Status.FAILED:
        st.error(state.message)
        if state.details:
            with st.expander("What went wrong"):
                st.text(state.details)
        with st.container(horizontal=True):
            retry = st.button("Try again", key="refresh_retry")
            dismiss = st.button("Dismiss", key="refresh_dismiss")
        if retry:
            _start(refresher)
        if dismiss:
            refresher.dismiss()
            st.rerun()
    elif state.status is Status.DONE and st.session_state.get("refresh_seen") != state.finished_at:
        st.session_state["refresh_seen"] = state.finished_at
        st.success(state.message)
    elif age is None:
        st.warning("There are no prices yet.")
        refresh_button(refresher, key="refresh_banner")
    elif age.stale:
        st.warning(f"{age.message()} Refreshing takes a few minutes, and you can keep using the app meanwhile.")
        refresh_button(refresher, key="refresh_banner")


def refresh_button(refresher: PriceRefresher, key: str) -> None:
    if st.button(REFRESH_LABEL, key=key, disabled=refresher.running):
        _start(refresher)


def _start(refresher: PriceRefresher) -> None:
    refresher.start()
    st.rerun()


@st.fragment(run_every=1.0)
def _progress(refresher: PriceRefresher) -> None:
    state = refresher.state()
    if state.status is not Status.RUNNING:
        st.rerun()  # the whole page, so the new prices file shows up in the sidebar
    st.progress(
        state.fraction,
        text=f"Refreshing prices ({state.current}). The app keeps using the old prices until this finishes.",
    )
