"""rimi.lv e-shop.

Search results are plain HTML: every card has a `data-gtm-eec-product` JSON
attribute (id, name, price) and a unit price like "5,69 €/kg". On product pages
the details tabs (amount, ingredients, nutrition table) are HTML inside JS string
literals in `Storefront.product_details_page`. Checked December 2026.
"""

import json
import logging
import re
from urllib.parse import quote

from bs4 import BeautifulSoup

from ..models import Ingredient, Nutrition
from .base import ProductDetails, ScrapeError, SearchHit, StoreScraper
from .text import detect_allergens, fold, parse_number, parse_pack_size

log = logging.getLogger(__name__)

BASE_URL = "https://www.rimi.lv"
UNIT_PRICE = re.compile(r"(\d+(?:[.,]\d+)?)\s*€\s*/\s*(kg|l|gab)", re.IGNORECASE)
JS_HTML_STRING = re.compile(r'html:\s*"((?:[^"\\]|\\.)*)"')
NUTRIENTS = {
    "energetiska vertiba": "kcal",
    "tauki": "fat",
    "oglhidrati": "carbs",
    "olbaltumvielas": "protein",
    "skiedrvielas": "fiber",
}


def parse_unit_price(text: str) -> tuple[float, str] | None:
    m = UNIT_PRICE.search(text or "")
    return (float(m.group(1).replace(",", ".")), m.group(2).lower()) if m else None


def parse_search(html: str, piece_g: float | None = None) -> list[SearchHit]:
    hits = []
    for card in BeautifulSoup(html, "html.parser").select("[data-product-code]"):
        try:
            meta = json.loads(card.get("data-gtm-eec-product") or "{}")
        except json.JSONDecodeError:
            meta = {}
        name_tag = card.select_one(".card__name")
        name = meta.get("name") or (name_tag.get_text(" ", strip=True) if name_tag else "")
        if not meta.get("price") or not name:
            continue
        price = float(meta["price"])
        link = card.select_one("a.card__url[href]")
        unit_tag = card.select_one(".card__price-per")
        unit_price = parse_unit_price(unit_tag.get_text(" ", strip=True)) if unit_tag else None

        if unit_price and unit_price[1] in ("kg", "l"):
            pack_g = round(price / unit_price[0] * 1000)
        else:
            pack_g = parse_pack_size(name, piece_g)
        hits.append(
            SearchHit(
                product_id=str(meta.get("id") or card["data-product-code"]),
                name=name,
                price_eur=price,
                pack_g=pack_g,
                url=BASE_URL + link["href"] if link else "",
            )
        )
    return hits


def details_html(html: str) -> BeautifulSoup:
    start = html.find("Storefront.product_details_page")
    if start < 0:
        return BeautifulSoup(html, "html.parser")
    script = html[start : html.find("</script>", start)]
    parts = []
    for m in JS_HTML_STRING.finditer(script):
        try:
            parts.append(json.loads(f'"{m.group(1)}"'))  # same escapes as JSON: \u0022, \/
        except json.JSONDecodeError:
            log.debug("rimi: skipped a details tab we couldn't decode")
    return BeautifulSoup("\n".join(parts), "html.parser")


def parse_nutrition(soup: BeautifulSoup) -> Nutrition | None:
    for table in soup.select("table"):
        if "uzturvert" not in fold(table.get_text(" ")):
            continue
        values = {}
        for row in table.select("tbody tr"):
            cells = [td.get_text(" ", strip=True) for td in row.find_all("td")]
            if len(cells) < 2:
                continue
            label = fold(cells[0])
            field = next((f for prefix, f in NUTRIENTS.items() if label.startswith(prefix)), None)
            if field == "kcal":
                kcal = re.search(r"(\d+(?:[.,]\d+)?)\s*kcal", cells[1], re.IGNORECASE)
                values["kcal"] = float(kcal.group(1).replace(",", ".")) if kcal else 0
            elif field:
                values[field] = parse_number(cells[1]) or 0
        if values:
            return Nutrition(**values)
    return None


def parse_product(html: str) -> ProductDetails:
    soup = details_html(html)
    pack_g = None
    for row in soup.select("dl .item"):
        dt, dd = row.find("dt"), row.find("dd")
        if dt and dd and fold(dt.get_text()).startswith("daudzums"):
            pack_g = parse_pack_size(dd.get_text(" ", strip=True))

    label_text = " ".join(
        block.get_text(" ", strip=True)
        for block in soup.select(".product__list-wrapper")
        if block.select_one(".heading") and fold(block.select_one(".heading").get_text()).startswith(("sastavdal", "alergen"))
    )
    nutrition = parse_nutrition(soup)
    if nutrition is None and pack_g is None and not label_text:
        raise ScrapeError("rimi: no product details in the page")
    return ProductDetails(
        nutrition=nutrition,
        allergens=detect_allergens(label_text),
        allergens_text=label_text[:500],
        pack_g=pack_g,
    )


class RimiScraper(StoreScraper):
    store = "rimi"

    def search(self, query: str, ingredient: Ingredient) -> list[SearchHit]:
        html = self.get(f"{BASE_URL}/e-veikals/lv/meklesana?query={quote(query)}")
        hits = parse_search(html, ingredient.piece_g)
        if not hits:
            log.warning("rimi: nothing parsed for %r", query)
            self.save_page(f"search_{query}", html)
        return hits

    def details(self, hit: SearchHit) -> ProductDetails:
        html = self.get(hit.url)
        try:
            return parse_product(html)
        except ScrapeError:
            self.save_page(f"product_{hit.product_id}", html)
            raise
