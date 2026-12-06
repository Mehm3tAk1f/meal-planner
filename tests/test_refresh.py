"""Price age and the background refresh. The shops are never contacted: scrapers are faked."""

import json
import os
import threading
from datetime import datetime, timedelta

import pytest

from mealplanner import config
from mealplanner.catalog import PriceSnapshot, load_prices
from mealplanner.models import Product
from mealplanner.refresh import PriceRefresher, Status, price_age
from mealplanner.scrapers import runner
from mealplanner.scrapers.base import Blocked, ScrapeError
from mealplanner.scrapers.runner import ScrapeResult, scrape_all, write_snapshot

NOW = datetime(2026, 12, 6, 12, 0).astimezone()


def snapshot(days_old=None, **kw):
    scraped = (NOW - timedelta(days=days_old)).isoformat() if days_old is not None else ""
    return PriceSnapshot(scraped_at=scraped, products=[], **kw)


def product(store, ingredient="oats"):
    return Product(store=store, ingredient=ingredient, product_id=f"{store}-{ingredient}", name="x 500g", price_eur=1.0, pack_g=500)



@pytest.mark.parametrize("days, stale", [(0, False), (3, False), (7, False), (8, True), (30, True)])
def test_prices_go_stale_after_a_week(days, stale):
    age = price_age(snapshot(days), now=NOW)
    assert age.days == days
    assert age.stale is stale


def test_message_says_how_old():
    assert price_age(snapshot(9), now=NOW).message() == "Prices are 9 days old."
    assert price_age(snapshot(1), now=NOW).message() == "Prices are 1 day old."
    assert price_age(snapshot(0), now=NOW).message() == "Prices are from today."


def test_sample_prices_are_always_stale(sample_prices):
    age = price_age(sample_prices, now=NOW)
    assert age.stale
    assert "sample" in age.message()


def test_falls_back_to_the_file_time(tmp_path):
    path = tmp_path / "old_prices.json"
    path.write_text("{}")
    ten_days_ago = (NOW - timedelta(days=10)).timestamp()
    os.utime(path, (ten_days_ago, ten_days_ago))
    age = price_age(snapshot(), path, now=NOW)
    assert age.days == 10 and age.stale


def test_unknown_age_counts_as_stale():
    age = price_age(PriceSnapshot(scraped_at="last tuesday", products=[]), now=NOW)
    assert age.days is None and age.stale



class FakeScraper:
    """Stands in for MaximaScraper and RimiScraper. `plan` maps ingredient key to products or an exception."""

    plan: dict = {}
    calls: list = []

    def __init__(self, delay_s=0, debug_dir=None):
        pass

    def scrape(self, ingredient, keep, details):
        FakeScraper.calls.append((self.store, ingredient.key))
        outcome = self.plan.get((self.store, ingredient.key), [product(self.store, ingredient.key)])
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def fake_shops(monkeypatch, plan):
    shops = {s: type(s, (FakeScraper,), {"store": s}) for s in ("maxima", "rimi")}
    FakeScraper.plan, FakeScraper.calls = plan, []
    monkeypatch.setattr(runner, "SCRAPERS", shops)


def test_scrape_all_reports_progress(monkeypatch, ingredients):
    fake_shops(monkeypatch, {})
    keys = ["oats", "milk", "rice"]
    seen = []
    result = scrape_all(ingredients, keys, ["maxima", "rimi"], progress=lambda d, t, what: seen.append((d, t)))
    assert len(result.products) == 6 and not result.blocked
    assert seen[0] == (0, 6) and seen[-1] == (6, 6)
    assert [d for d, _ in seen] == sorted(d for d, _ in seen)


def test_a_blocked_shop_is_skipped_and_reported(monkeypatch, ingredients):
    fake_shops(monkeypatch, {("maxima", "milk"): Blocked("maxima answered 403")})
    result = scrape_all(ingredients, ["oats", "milk", "rice"], ["maxima", "rimi"])
    assert "maxima" in result.blocked
    assert ("maxima", "rice") not in FakeScraper.calls  # stopped asking
    assert {p.store for p in result.products} == {"maxima", "rimi"}


def test_many_errors_in_a_row_give_up_on_that_shop(monkeypatch, ingredients):
    keys = list(ingredients)[:8]
    fake_shops(monkeypatch, {("rimi", k): ScrapeError("no network") for k in keys})
    result = scrape_all(ingredients, keys, ["rimi"])
    assert "rimi" in result.blocked
    assert len(FakeScraper.calls) == runner.MAX_ERRORS_IN_A_ROW


def test_write_snapshot_leaves_no_partial_file(tmp_path):
    out = write_snapshot([product("rimi")], tmp_path / "new_prices.json")
    assert [p.name for p in tmp_path.iterdir()] == ["new_prices.json"]
    loaded = load_prices(out)
    assert len(loaded.products) == 1 and not loaded.is_sample and loaded.scraped_at


def test_command_line_still_writes_a_file(monkeypatch, tmp_path):
    fake_shops(monkeypatch, {})
    out = tmp_path / "cli_prices.json"
    assert runner.main(["--only", "oats", "milk", "--delay", "0", "--out", str(out)]) == 0
    assert len(json.loads(out.read_text())["products"]) == 4




def fake_scrape(result):
    def scrape(ingredients, keys, stores, delay, progress):
        progress(1, 2, "Rimi: Oats")
        if isinstance(result, Exception):
            raise result
        return result

    return scrape


def recording_write(tmp_path):
    written = []

    def write(products):
        written.append(products)
        return tmp_path / "new_prices.json"

    return write, written


def test_successful_refresh_writes_a_file(tmp_path):
    write, written = recording_write(tmp_path)
    ok = ScrapeResult(products=[product("maxima"), product("rimi")], missing=["rimi/milk"])
    refresher = PriceRefresher(scrape=fake_scrape(ok), write=write)
    assert refresher.start()
    state = refresher.wait(5)
    assert state.status is Status.DONE
    assert len(written) == 1
    assert "2 products" in state.message and "1 searches found nothing" in state.message


def test_blocked_shop_keeps_the_old_prices(tmp_path):
    write, written = recording_write(tmp_path)
    blocked = ScrapeResult(products=[product("rimi")], blocked={"maxima": "maxima answered 403."})
    refresher = PriceRefresher(scrape=fake_scrape(blocked), write=write)
    refresher.start()
    state = refresher.wait(5)
    assert state.status is Status.FAILED
    assert written == []
    assert "old prices are still in use" in state.message and "Maxima" in state.message
    assert "403" in state.details


def test_shop_with_no_products_counts_as_failed(tmp_path):
    write, written = recording_write(tmp_path)
    refresher = PriceRefresher(scrape=fake_scrape(ScrapeResult(products=[product("maxima")])), write=write)
    refresher.start()
    state = refresher.wait(5)
    assert state.status is Status.FAILED and written == []
    assert "Rimi" in state.message


def test_a_crash_in_the_scraper_does_not_escape(tmp_path):
    write, written = recording_write(tmp_path)
    refresher = PriceRefresher(scrape=fake_scrape(RuntimeError("site changed")), write=write)
    refresher.start()
    state = refresher.wait(5)
    assert state.status is Status.FAILED and written == []
    assert "site changed" in state.details


def test_only_one_refresh_at_a_time(tmp_path):
    release = threading.Event()
    started = threading.Event()

    def slow_scrape(ingredients, keys, stores, delay, progress):
        progress(3, 10, "Maxima: Rice")
        started.set()
        release.wait(5)
        return ScrapeResult(products=[product("maxima"), product("rimi")])

    refresher = PriceRefresher(scrape=slow_scrape, write=recording_write(tmp_path)[0])
    assert refresher.start()
    started.wait(5)
    assert refresher.running
    assert refresher.state().fraction == pytest.approx(0.3)
    assert not refresher.start()
    refresher.dismiss()  # ignored while running
    assert refresher.running
    release.set()
    assert refresher.wait(5).status is Status.DONE
    refresher.dismiss()
    assert refresher.state().status is Status.IDLE


def test_stale_after_comes_from_config(monkeypatch):
    monkeypatch.setattr(config, "STALE_AFTER_DAYS", 2)
    assert price_age(snapshot(3), now=NOW).stale
