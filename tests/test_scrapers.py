"""Parsers against trimmed copies of the real pages (December 2026). No network."""

import pytest

from mealplanner.models import Allergen
from mealplanner.scrapers import maxima, rimi
from mealplanner.scrapers.base import ScrapeError, SearchHit, StoreScraper
from mealplanner.scrapers.text import detect_allergens, fold, name_matches, parse_pack_size


@pytest.mark.parametrize(
    "name, piece_g, expected",
    [
        ("Piens 2.5% 1l", None, 1000),
        ("Makaroni 500g", None, 500),
        ("Smalcināti tomāti 2x400g", None, 800),
        ("Tunzivs savā sulā 185g (140g)", None, 140),
        ("Sojas mērce 150 ml", None, 150),
        ("Olas M 10gab.", 60, 600),
        ("Banāni kg", None, None),
    ],
)
def test_pack_size_from_name(name, piece_g, expected):
    assert parse_pack_size(name, piece_g) == expected


def test_matching_ignores_accents():
    assert fold("Cāļa krūtiņas fileja") == "cala krutinas fileja"
    assert name_matches("Cāļa krūtiņas fileja 500g", ("krutin",), ("kupin",))
    assert not name_matches("Cāļa krūtiņas kūpinātas 200g", ("krutin",), ("kupin",))


def test_allergen_words():
    assert detect_allergens("Sastāvs: piens un tā produkti") == {Allergen.MILK}
    assert detect_allergens("zemesrieksti, sāls") == {Allergen.PEANUTS}
    assert detect_allergens("lazdu rieksti, KVIEŠU milti") == {Allergen.TREE_NUTS, Allergen.GLUTEN}


def test_maxima_search(page):
    hits = {h.product_id: h for h in maxima.parse_search(page("maxima_search.html"), piece_g=60)}
    assert "000000000001377777" not in hits  # inactive
    loose = hits["000000000001315265"]  # sold by weight in 0.5 kg steps
    assert (loose.pack_g, loose.price_eur) == (500, 3.5)
    packed = hits["000000000001360831"]
    assert (packed.pack_g, packed.price_eur) == (500, 4.15)
    assert packed.url == "https://barbora.lv/p/cala-krutinas-fileja-bez-antib-wd-500-g"
    assert hits["000000000001388888"].pack_g == 600  # ten eggs


def test_maxima_product(page):
    details = maxima.parse_product(page("maxima_product.html"))
    assert (details.nutrition.kcal, details.nutrition.protein) == (99, 8.7)
    assert Allergen.MILK in details.allergens


def test_maxima_page_without_data():
    with pytest.raises(ScrapeError):
        maxima.parse_product("<html></html>")


def test_rimi_search(page):
    hits = {h.product_id: h for h in rimi.parse_search(page("rimi_search.html"), piece_g=60)}
    assert hits["812523"].pack_g == 1000
    assert (hits["813042"].pack_g, hits["813042"].price_eur) == (500, 3.59)
    assert hits["813042"].url.startswith("https://www.rimi.lv/e-veikals/lv/produkti/")
    assert hits["700001"].pack_g == 600


def test_rimi_product(page):
    details = rimi.parse_product(page("rimi_product.html"))
    assert details.pack_g == 500
    assert (details.nutrition.kcal, details.nutrition.protein, details.nutrition.fat) == (110, 23.4, 1.5)
    assert Allergen.SOY in details.allergens


class FakeShop(StoreScraper):
    store = "fake"

    def search(self, query, ingredient):
        return [
            SearchHit("1", "Cāļa krūtiņas fileja 500g", 4.0, 500, ""),
            SearchHit("2", "Cāļa krūtiņas kūpinātas 200g", 1.0, 200, ""),  # smoked, excluded
            SearchHit("3", "Cāļa krūtiņas fileja kg", 6.0, 1000, ""),
            SearchHit("4", "Cāļa krūtiņas fileja", 3.0, None, ""),  # no size, skipped
        ]

    def details(self, hit):
        raise AssertionError("details not requested")


def test_scrape_keeps_matching_products_cheapest_per_kg_first(ingredients):
    chicken = ingredients["chicken_breast"].model_copy(update={"search": {"fake": "cala fileja"}})
    products = FakeShop(delay_s=0).scrape(chicken)
    assert [p.product_id for p in products] == ["3", "1"]
    assert all(p.allergens >= chicken.allergens for p in products)
