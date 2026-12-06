"""Maxima

The site is a Remix app and puts its data in the page as
`window.__remixContext = {...};`. Inside that are React Query results:
`searchConstructorSearch` on search pages and `productProductByUrl` on product
pages (with nutrients per 100 g and an allergens text). Checked December 2026.
"""

import json
import logging
from urllib.parse import quote

from bs4 import BeautifulSoup

from ..models import Ingredient, Nutrition
from .base import ProductDetails, ScrapeError, SearchHit, StoreScraper
from .text import detect_allergens, parse_number, parse_pack_size

log = logging.getLogger(__name__)

BASE_URL = "https://barbora.lv"
MARKER = "window.__remixContext = "


def remix_context(html: str) -> dict | None:
    start = html.find(MARKER)
    if start < 0:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(html, start + len(MARKER))
    except json.JSONDecodeError:
        return None
    return data


def find_query(context: dict, query_id: str):
    for route in (context.get("state") or {}).get("loaderData", {}).values():
        for query in ((route or {}).get("dehydratedState") or {}).get("queries", []):
            key = query.get("queryKey") or [{}]
            if isinstance(key[0], dict) and key[0].get("_id") == query_id:
                return query.get("state", {}).get("data")
    return None


def to_hit(item: dict, piece_g: float | None = None) -> SearchHit | None:
    if item.get("status") not in (None, "active") or not item.get("price"):
        return None
    name = item.get("title", "").strip()
    price = float(item["price"])
    unit = item.get("unit") or {}
    per_unit = item.get("comparativeUnit") or {}

    if unit.get("type") == "kg":
        # Loose goods: "price" is per kg and you order in steps of unit.min kg.
        min_kg = float(unit.get("min") or 1)
        pack_g, price = min_kg * 1000, price * min_kg
    elif per_unit.get("type") in ("kg", "l") and per_unit.get("price"):
        pack_g = round(price / float(per_unit["price"]) * 1000)
    else:
        pack_g = parse_pack_size(name, piece_g)

    slug = item.get("url", "")
    return SearchHit(
        product_id=str(item.get("id", slug)),
        name=name,
        price_eur=round(price, 2),
        pack_g=pack_g,
        url=f"{BASE_URL}/p/{slug}" if slug else "",
    )


def parse_search(html: str, piece_g: float | None = None) -> list[SearchHit]:
    context = remix_context(html)
    data = find_query(context, "searchConstructorSearch") if context else None
    if data:
        return [hit for item in data.get("inventories", []) if (hit := to_hit(item, piece_g))]
    return parse_search_cards(html, piece_g)


def parse_search_cards(html: str, piece_g: float | None = None) -> list[SearchHit]:
    # Fallback for when the JSON is missing: cards have schema.org price tags.
    soup = BeautifulSoup(html, "html.parser")
    hits = []
    for offer in soup.select('[itemprop="offers"]'):
        price = offer.select_one('meta[itemprop="price"]')
        card = offer.find_parent(lambda tag: tag.name in ("li", "div") and tag.select_one('a[href^="/p/"]'))
        link = card.select_one('a[href^="/p/"]') if card else None
        if not price or not link:
            continue
        name = link.get_text(" ", strip=True)
        hits.append(
            SearchHit(
                product_id=link["href"].rsplit("/", 1)[-1],
                name=name,
                price_eur=parse_number(price.get("content", "")) or 0,
                pack_g=parse_pack_size(name, piece_g),
                url=BASE_URL + link["href"],
            )
        )
    return hits


def parse_product(html: str) -> ProductDetails:
    context = remix_context(html)
    data = find_query(context, "productProductByUrl") if context else None
    if not data:
        raise ScrapeError("maxima: no product data in the page")

    nutrients = data.get("nutrients") or {}

    def value(name: str) -> float:
        return float((nutrients.get(name) or {}).get("value") or 0)

    nutrition = None
    if nutrients:
        nutrition = Nutrition(
            kcal=value("calories"), protein=value("protein"), carbs=value("carbohydrates"), fat=value("fat")
        )
    allergens = data.get("allergens") or ""
    return ProductDetails(
        nutrition=nutrition,
        allergens=detect_allergens(f"{allergens} {data.get('ingredients') or ''}"),
        allergens_text=allergens.strip(),
    )


class MaximaScraper(StoreScraper):
    store = "maxima"

    def search(self, query: str, ingredient: Ingredient) -> list[SearchHit]:
        html = self.get(f"{BASE_URL}/search?q={quote(query)}")
        hits = parse_search(html, ingredient.piece_g)
        if not hits:
            log.warning("maxima: nothing parsed for %r", query)
            self.save_page(f"search_{query}", html)
        return hits

    def details(self, hit: SearchHit) -> ProductDetails:
        html = self.get(hit.url)
        try:
            return parse_product(html)
        except ScrapeError:
            self.save_page(f"product_{hit.product_id}", html)
            raise
