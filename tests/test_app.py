"""Runs app.py headlessly with Streamlit's test runner."""

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from mealplanner import config
from mealplanner.models import Allergen

APP = str(Path(__file__).parents[1] / "app.py")


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_DB_PATH", tmp_path / "plans.db")
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)  # so a real .env isn't read
    monkeypatch.delenv("LLM_API_KEY", raising=False)


@pytest.fixture
def app(app_env):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    return at


def press_plan(app):
    next(b for b in app.button if b.label == "Plan my week").click().run()


def test_starts_cleanly(app):
    assert not app.exception
    assert any(b.label == "Plan my week" for b in app.button)


def test_plan_is_shown_and_saved(app):
    press_plan(app)
    assert not app.exception and not app.error
    assert any("for the week" in m.value for m in app.markdown)
    from mealplanner.ui import resources

    assert len(resources.plan_store().all()) == 1


def test_allergy_warning_when_allergies_are_set(app):
    allergies = next(m for m in app.multiselect if m.label == "Allergies")
    allergies.set_value([Allergen.GLUTEN])
    press_plan(app)
    assert not app.exception
    assert any("Leaving out gluten" in w.value and "check the label" in w.value for w in app.warning)


def test_swap_button_says_when_there_is_no_key(app):
    press_plan(app)
    button = next(b for b in app.button if b.label == "Suggest a swap")
    assert button.disabled
    assert any("LLM key is not configured" in c.value for c in app.caption)


def test_a_swap_can_be_used(app, monkeypatch):
    from mealplanner.ui import resources, swap_view
    from test_swap import GOOD, FakeModel

    monkeypatch.setenv("LLM_API_KEY", "test")
    monkeypatch.setattr(swap_view, "openai_chat", lambda settings: FakeModel(GOOD))
    press_plan(app)
    next(b for b in app.button if b.label == "Suggest a swap").click().run()
    assert not app.exception and not app.error
    next(b for b in app.button if b.label == "Use this swap").click().run()
    assert not app.exception
    assert len(resources.plan_store().all()) == 2
    assert any("was swapped for" in c.value for c in app.caption)



def write_prices(folder, name, days_old):
    from mealplanner.catalog import load_prices

    sample = load_prices(config.SAMPLE_PRICES_FILE)
    scraped = (datetime.now().astimezone() - timedelta(days=days_old)).isoformat(timespec="seconds")
    snap = sample.model_copy(update={"scraped_at": scraped, "is_sample": False, "note": ""})
    path = folder / name
    path.write_text(snap.model_dump_json(exclude={"source"}), encoding="utf-8")
    return path


@pytest.fixture
def prices_dir(tmp_path, monkeypatch):
    folder = tmp_path / "prices"
    folder.mkdir()
    monkeypatch.setattr(config, "PRICES_DIR", folder)
    return folder


@pytest.fixture
def refresher(monkeypatch, prices_dir):
    """A refresher whose 'scrape' returns the sample products, or a blocked result after .block()."""
    from mealplanner.catalog import load_prices
    from mealplanner.refresh import PriceRefresher
    from mealplanner.scrapers.runner import ScrapeResult, write_snapshot
    from mealplanner.ui import resources

    outcome = {"blocked": {}}

    def scrape(ingredients, keys, stores, delay, progress):
        progress(1, 1, "test")
        return ScrapeResult(products=load_prices(config.SAMPLE_PRICES_FILE).products, blocked=outcome["blocked"])

    r = PriceRefresher(scrape=scrape, write=lambda products: write_snapshot(products, prices_dir / "2099-01-01T0000_prices.json"))
    r.block = lambda: outcome.update(blocked={"maxima": "maxima answered 403, so it's blocking us for now."})
    monkeypatch.setattr(resources, "refresher", lambda: r)
    return r


def start(app_path=APP):
    at = AppTest.from_file(app_path, default_timeout=30)
    at.run()
    return at


def press_refresh(at, refresher):
    """Returns the success messages seen on the way. The fake scrape can finish before the first rerun."""
    next(b for b in at.button if b.label == "Refresh prices").click().run()
    seen = [s.value for s in at.success]
    refresher.wait(5)
    at.run()
    return seen + [s.value for s in at.success]


def test_fresh_prices_show_no_banner(app_env, prices_dir, refresher):
    write_prices(prices_dir, "2026-12-05T1000_prices.json", days_old=2)
    at = start()
    assert not at.exception
    assert not any("days old" in w.value for w in at.warning)
    assert sum(b.label == "Refresh prices" for b in at.button) == 1  # only the one in the Prices tab


def test_old_prices_offer_a_refresh(app_env, prices_dir, refresher):
    write_prices(prices_dir, "2026-11-20T1000_prices.json", days_old=10)
    at = start()
    assert not at.exception
    assert any("Prices are 10 days old" in w.value for w in at.warning)
    successes = press_refresh(at, refresher)
    assert not at.exception and not at.error
    assert any("Prices updated" in s for s in successes)
    assert not any("days old" in w.value for w in at.warning)
    assert (prices_dir / "2099-01-01T0000_prices.json").exists()
    assert next(s for s in at.selectbox if s.label == "Prices").value.name == "2099-01-01T0000_prices.json"


def test_sample_prices_offer_a_refresh(app_env, prices_dir, refresher):
    at = start()
    assert any("sample prices" in w.value for w in at.warning)


def test_failed_refresh_keeps_the_old_prices(app_env, prices_dir, refresher):
    old = write_prices(prices_dir, "2026-11-20T1000_prices.json", days_old=10)
    refresher.block()
    at = start()
    press_refresh(at, refresher)
    assert not at.exception
    assert any("old prices are still in use" in e.value and "Maxima" in e.value for e in at.error)
    assert [p.name for p in prices_dir.iterdir()] == [old.name]
    press_plan(at)  # planning still works on the old prices
    assert not at.exception
    assert any("for the week" in m.value for m in at.markdown)
    next(b for b in at.button if b.label == "Dismiss").click().run()
    assert not at.error
    assert any("10 days old" in w.value for w in at.warning)


def test_progress_bar_while_refreshing(app_env, prices_dir, monkeypatch):
    import threading

    from mealplanner.refresh import PriceRefresher
    from mealplanner.scrapers.runner import ScrapeResult
    from mealplanner.ui import resources

    release = threading.Event()

    def slow_scrape(ingredients, keys, stores, delay, progress):
        progress(5, 10, "Rimi: Oats")
        release.wait(10)
        return ScrapeResult()  # nothing found, so it fails and keeps the old prices

    r = PriceRefresher(scrape=slow_scrape, write=lambda products: None)
    monkeypatch.setattr(resources, "refresher", lambda: r)
    write_prices(prices_dir, "2026-11-20T1000_prices.json", days_old=10)
    at = start()
    next(b for b in at.button if b.label == "Refresh prices").click().run()
    try:
        assert not at.exception
        bar = at.get("progress")[0]
        assert "Rimi: Oats" in bar.proto.text and "keeps using the old prices" in bar.proto.text
        press_plan(at)  # the app still works while it runs
        assert not at.exception
        assert any("for the week" in m.value for m in at.markdown)
        assert next(b for b in at.button if b.label == "Refresh prices").disabled
    finally:
        release.set()
        r.wait(5)
