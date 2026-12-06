"""How old the prices are, and refreshing them in a background thread.

The app never scrapes on its own. It only offers a button once the newest price
file is older than config.STALE_AFTER_DAYS, because a full scrape takes a few
minutes and hitting the shops on every start is a good way to get blocked.
While a refresh runs, the app keeps using the old file. A new file is written
only when every shop answered, so a failed or half-blocked refresh leaves the
old prices exactly as they were.
"""

import logging
import threading
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path

from . import config
from .catalog import PriceSnapshot, load_ingredients
from .scrapers.runner import scrape_all, write_snapshot

log = logging.getLogger(__name__)



@dataclass(frozen=True)
class PriceAge:
    is_sample: bool
    age: timedelta | None  # None when nothing tells us

    @property
    def days(self) -> int | None:
        return None if self.age is None else self.age.days

    @property
    def stale(self) -> bool:
        return self.is_sample or self.age is None or self.age > timedelta(days=config.STALE_AFTER_DAYS)

    def message(self) -> str:
        if self.is_sample:
            return "You're using the bundled sample prices, which are made up."
        if self.days is None:
            return "Can't tell how old these prices are."
        if self.days == 0:
            return "Prices are from today."
        return f"Prices are {self.days} day{'s' if self.days != 1 else ''} old."


def price_age(snapshot: PriceSnapshot, path: Path | None = None, now: datetime | None = None) -> PriceAge:
    """Uses the scrape time written in the file, or the file's modified time if that's missing."""
    now = now or datetime.now().astimezone()
    scraped = None
    if snapshot.scraped_at:
        try:
            scraped = datetime.fromisoformat(snapshot.scraped_at)
        except ValueError:
            pass
    if scraped is None and path is not None and path.exists():
        scraped = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
    if scraped is not None and scraped.tzinfo is None:
        scraped = scraped.astimezone()  # treat a naive time as local
    age = max(now - scraped, timedelta(0)) if scraped else None
    return PriceAge(is_sample=snapshot.is_sample, age=age)




class Status(Enum):
    IDLE = "idle"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


@dataclass(frozen=True)
class RefreshState:
    status: Status = Status.IDLE
    done: int = 0
    total: int = 0
    current: str = ""
    message: str = ""
    details: str = ""  # the raw errors, for an expander
    out_path: Path | None = None
    finished_at: datetime | None = None

    @property
    def fraction(self) -> float:
        return min(self.done / self.total, 1.0) if self.total else 0.0


class PriceRefresher:
    """Runs one scrape at a time in a daemon thread. Safe to share between Streamlit sessions.

    `scrape` and `write` default to the real scraper. Tests pass fakes, since the
    shops can't be reached from cloud machines anyway.
    """

    def __init__(self, scrape=scrape_all, write=write_snapshot, stores=None, delay: float = 1.5):
        self._scrape = scrape
        self._write = write
        self.stores = list(stores or config.STORES)
        self.delay = delay
        self._lock = threading.Lock()
        self._state = RefreshState()
        self._thread: threading.Thread | None = None

    def state(self) -> RefreshState:
        with self._lock:
            return self._state

    @property
    def running(self) -> bool:
        return self.state().status is Status.RUNNING

    def start(self) -> bool:
        """Starts a refresh. Returns False if one is already running."""
        with self._lock:
            if self._state.status is Status.RUNNING:
                return False
            self._state = RefreshState(status=Status.RUNNING, current="Starting")
            self._thread = threading.Thread(target=self._run, name="price-refresh", daemon=True)
            self._thread.start()
        return True

    def wait(self, timeout: float | None = None) -> RefreshState:
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
        return self.state()

    def dismiss(self) -> None:
        """Forgets the last result, unless a refresh is running."""
        with self._lock:
            if self._state.status is not Status.RUNNING:
                self._state = RefreshState()

    def _update(self, **changes) -> None:
        with self._lock:
            self._state = replace(self._state, **changes)

    def _progress(self, done: int, total: int, current: str) -> None:
        self._update(done=done, total=total, current=current)

    def _finish(self, status: Status, message: str, out_path: Path | None = None, details: str = "") -> None:
        self._update(
            status=status, message=message, details=details, out_path=out_path, finished_at=datetime.now().astimezone()
        )

    def _run(self) -> None:
        try:
            ingredients = load_ingredients()
            result = self._scrape(
                ingredients, list(ingredients), self.stores, delay=self.delay, progress=self._progress
            )
            # A shop that was blocked part way would leave the plan with half its prices, so that counts as failed too.
            empty = result.stores_without_products(self.stores)
            failed = {
                s: result.blocked.get(s, "it returned no products.")
                for s in self.stores
                if s in result.blocked or s in empty
            }
            if failed:
                shops = " and ".join(config.STORES.get(s, s) for s in failed)
                self._finish(
                    Status.FAILED,
                    f"Couldn't get prices from {shops}, so the old prices are still in use. "
                    "The shops block cloud servers, so refreshing only works on your own computer. "
                    "If you are on your own computer, wait a while and try again.",
                    details="\n\n".join(f"{config.STORES.get(s, s)}: {why}" for s, why in failed.items()),
                )
                return
            out = self._write(result.products)
            note = f" {len(result.missing)} searches found nothing." if result.missing else ""
            self._finish(Status.DONE, f"Prices updated: {len(result.products)} products.{note}", out)
        except Exception as e:  # anything at all: the app must keep working on the old prices
            log.exception("Price refresh failed")
            self._finish(
                Status.FAILED,
                "The refresh stopped with an error, so the old prices are still in use.",
                details=f"{type(e).__name__}: {e}",
            )
