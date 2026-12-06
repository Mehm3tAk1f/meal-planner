import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

import requests

from ..models import Allergen, Ingredient, Nutrition, Product
from .text import name_matches

log = logging.getLogger(__name__)

# Look like a normal page load. Some shops only put product data into the HTML
# for top-level navigations, and serve an empty shell to anything else.
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "lv-LV,lv;q=0.9,en;q=0.8",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}


class ScrapeError(RuntimeError):
    pass


class Blocked(ScrapeError):
    pass


@dataclass
class SearchHit:
    product_id: str
    name: str
    price_eur: float
    pack_g: float | None
    url: str


@dataclass
class ProductDetails:
    nutrition: Nutrition | None = None
    allergens: frozenset[Allergen] = frozenset()
    allergens_text: str = ""
    pack_g: float | None = None


class StoreScraper(ABC):
    store = ""

    def __init__(self, delay_s: float = 1.5, debug_dir: Path | None = None):
        self.delay_s = delay_s
        self.debug_dir = debug_dir
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self._last_request = 0.0

    @abstractmethod
    def search(self, query: str, ingredient: Ingredient) -> list[SearchHit]: ...

    @abstractmethod
    def details(self, hit: SearchHit) -> ProductDetails: ...

    def get(self, url: str) -> str:
        time.sleep(max(0.0, self.delay_s - (time.monotonic() - self._last_request)))
        self._last_request = time.monotonic()
        log.debug("GET %s", url)
        try:
            resp = self.session.get(url, timeout=20)
        except requests.RequestException as e:
            raise ScrapeError(f"{self.store}: {e}") from e
        if resp.status_code in (403, 429):
            raise Blocked(f"{self.store} answered {resp.status_code}, so it's blocking us for now.")
        if resp.status_code != 200:
            raise ScrapeError(f"{self.store}: HTTP {resp.status_code} for {url}")
        return resp.text

    def save_page(self, name: str, html: str) -> None:
        """Keep pages we couldn't parse (with --debug-dir) so the parser can be fixed."""
        if not self.debug_dir:
            return
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        path = self.debug_dir / f"{self.store}_{''.join(c if c.isalnum() else '_' for c in name)[:80]}.html"
        path.write_text(html, encoding="utf-8")
        log.info("Saved %s", path)

    def scrape(self, ingredient: Ingredient, keep: int = 3, with_details: bool = False) -> list[Product]:
        query = ingredient.search.get(self.store)
        if not query:
            return []
        hits = self.search(query, ingredient)
        matched = [
            h for h in hits if h.price_eur > 0 and h.pack_g and name_matches(h.name, ingredient.match_any, ingredient.exclude)
        ]
        matched.sort(key=lambda h: (h.price_eur / h.pack_g, h.name))  # cheapest per kg first

        products = []
        for hit in matched[:keep]:
            details = ProductDetails()
            if with_details:
                try:
                    details = self.details(hit)
                except ScrapeError as e:
                    log.warning("%s", e)
            products.append(
                Product(
                    store=self.store,
                    ingredient=ingredient.key,
                    product_id=hit.product_id,
                    name=hit.name.strip(),
                    price_eur=round(hit.price_eur, 2),
                    pack_g=details.pack_g or hit.pack_g,
                    url=hit.url,
                    # Never less strict than our own ingredient data, whatever the shop says.
                    allergens=details.allergens | ingredient.allergens,
                    allergens_text=details.allergens_text,
                    nutrition=details.nutrition,
                )
            )
        log.info("%-8s %-18s %2d found, %2d matched, kept %d", self.store, ingredient.key, len(hits), len(matched), len(products))
        return products
