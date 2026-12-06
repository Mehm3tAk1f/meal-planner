import argparse
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .. import config
from ..catalog import PriceSnapshot, load_ingredients
from ..models import Ingredient, Product
from .maxima import MaximaScraper
from .base import Blocked, ScrapeError
from .rimi import RimiScraper

SCRAPERS = {"maxima": MaximaScraper, "rimi": RimiScraper}
MAX_ERRORS_IN_A_ROW = 5
log = logging.getLogger("mealplanner.scrapers")


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog="python -m mealplanner.scrapers", description="Fetch prices into data/prices/.")
    p.add_argument("--stores", nargs="+", choices=SCRAPERS, default=list(SCRAPERS))
    p.add_argument("--only", nargs="+", metavar="INGREDIENT", help="only these ingredient keys")
    p.add_argument("--keep", type=int, default=3, help="products to keep per ingredient and store (default 3)")
    p.add_argument("--details", action="store_true", help="also open product pages for nutrition and allergens")
    p.add_argument("--delay", type=float, default=1.5, help="seconds between requests (default 1.5)")
    p.add_argument("--out", type=Path, help="output file (default data/prices/<date>_prices.json)")
    p.add_argument("--debug-dir", type=Path, help="save pages that fail to parse here")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


@dataclass
class ScrapeResult:
    products: list[Product] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # "store/ingredient" with no match
    blocked: dict[str, str] = field(default_factory=dict)  # store -> message
    errors: list[str] = field(default_factory=list)

    def stores_without_products(self, stores) -> list[str]:
        found = {p.store for p in self.products}
        return [s for s in stores if s not in found]


Progress = Callable[[int, int, str], None]


def scrape_all(
    ingredients: dict[str, Ingredient],
    keys: list[str],
    stores: list[str],
    keep: int = 3,
    details: bool = False,
    delay: float = 1.5,
    debug_dir: Path | None = None,
    progress: Progress | None = None,
) -> ScrapeResult:
    """Search every store for every ingredient. Used by the command line and by the app's refresh button."""
    result = ScrapeResult()
    total, done = len(stores) * len(keys), 0
    for store in stores:
        scraper = SCRAPERS[store](delay_s=delay, debug_dir=debug_dir)
        errors_in_a_row = 0
        for i, key in enumerate(keys):
            if progress:
                progress(done, total, f"{config.STORES.get(store, store)}: {ingredients[key].name}")
            try:
                found = scraper.scrape(ingredients[key], keep, details)
            except Blocked as e:
                log.error("%s Skipping the rest of %s. Try again later with a bigger --delay.", e, store)
                result.blocked[store] = str(e)
                done += len(keys) - i
                break
            except ScrapeError as e:
                log.error("%s", e)
                result.errors.append(str(e))
                errors_in_a_row += 1
                if errors_in_a_row >= MAX_ERRORS_IN_A_ROW:
                    # No network, or the site changed. Either way the rest would fail too.
                    log.error("%d errors in a row from %s, so skipping the rest of it.", errors_in_a_row, store)
                    result.blocked[store] = f"{errors_in_a_row} requests in a row failed. The last one: {e}"
                    result.missing.append(f"{store}/{key}")
                    done += len(keys) - i
                    break
                found = []
            else:
                errors_in_a_row = 0
            done += 1
            if not found:
                result.missing.append(f"{store}/{key}")
            result.products += found
    if progress:
        progress(total, total, "Done")
    return result


def write_snapshot(products: list[Product], out: Path | None = None) -> Path:
    """Write a price file. It goes to a temporary name first, so the app never reads half a file."""
    now = datetime.now().astimezone()
    out = out or config.PRICES_DIR / f"{now:%Y-%m-%dT%H%M}_prices.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    snapshot = PriceSnapshot(scraped_at=now.isoformat(timespec="seconds"), products=products)
    tmp = out.with_name(out.name + ".part")
    tmp.write_text(snapshot.model_dump_json(indent=2, exclude={"source"}), encoding="utf-8")
    tmp.replace(out)
    return out


def main(argv=None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")

    ingredients = load_ingredients()
    keys = args.only or list(ingredients)
    if unknown := [k for k in keys if k not in ingredients]:
        log.error("Unknown ingredient keys: %s", ", ".join(unknown))
        return 2

    result = scrape_all(ingredients, keys, args.stores, args.keep, args.details, args.delay, args.debug_dir)
    if not result.products:
        log.error("Got nothing, so no file was written.")
        return 1

    out = write_snapshot(result.products, args.out)
    log.info("Wrote %d products to %s", len(result.products), out)
    if result.missing:
        log.warning("No match for: %s", ", ".join(result.missing))
        log.warning("Adjust 'search', 'match_any' or 'exclude' for those in mealplanner/data/ingredients.json.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
