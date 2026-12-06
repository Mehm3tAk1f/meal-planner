import re
import unicodedata

from ..models import Allergen


def fold(text: str) -> str:
    """'Cāļa krūtiņa' -> 'cala krutina', so match words don't need Latvian accents."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def parse_number(text: str) -> float | None:
    m = re.search(r"\d+(?:[.,]\d+)?", text or "")
    return float(m.group(0).replace(",", ".")) if m else None


SIZE = re.compile(r"(?:(\d+)\s*[x×]\s*)?(\d+(?:[.,]\d+)?)\s*(kg|g|gr|l|ml|cl)\b", re.IGNORECASE)
PIECES = re.compile(r"(\d+)\s*(?:gab|gb|pcs)\b", re.IGNORECASE)
GRAMS_PER_UNIT = {"kg": 1000, "l": 1000, "g": 1, "gr": 1, "ml": 1, "cl": 10}


def parse_pack_size(name: str, piece_g: float | None = None) -> float | None:
    """Grams (or ml) in a pack, from names like '2x400g' or 'Olas 10gab.'.

    Takes the last size in the name because tins are written
    'Tunzivs 185g (140g)' and the drained weight is what we cook with.
    """
    sizes = SIZE.findall(name or "")
    if sizes:
        count, value, unit = sizes[-1]
        return round(int(count or 1) * float(value.replace(",", ".")) * GRAMS_PER_UNIT[unit.lower()], 1)
    pieces = PIECES.search(name or "")
    if pieces and piece_g:
        return int(pieces.group(1)) * piece_g
    return None


# Matched against folded text. Peanuts go first and are removed from the text,
# otherwise "zemesrieksti" (peanuts) would also count as "rieksti" (nuts).
ALLERGEN_WORDS = [
    (Allergen.PEANUTS, ["zemesriekst"]),
    (Allergen.GLUTEN, ["gluten", "kviesi", "kviesu", "rudz", "miez", "auzu", "auzas", "speltas"]),
    (Allergen.MILK, ["piens", "piena", "laktoz", "sviest", "krejum", "sukalas", "kazein"]),
    (Allergen.EGGS, ["olas", "olu ", "olu,", "olu.", "olu)"]),
    (Allergen.TREE_NUTS, ["riekst", "mandel", "lazdu", "pistac", "pekan", "makadamij", "kesj"]),
    (Allergen.SOY, ["soj"]),
    (Allergen.FISH, ["zivis", "zivju", "zivs"]),
    (Allergen.CRUSTACEANS, ["vezveid", "garnel", "krabj"]),
    (Allergen.MOLLUSCS, ["gliemj", "molusk"]),
    (Allergen.SESAME, ["sezam"]),
    (Allergen.CELERY, ["selerij"]),
    (Allergen.MUSTARD, ["sinep"]),
    (Allergen.SULPHITES, ["sulfit", "sera dioksid"]),
    (Allergen.LUPIN, ["lupin"]),
]


def detect_allergens(label_text: str) -> frozenset[Allergen]:
    # Simple keyword search, so "bez piena" (milk-free) still counts as milk.
    # Erring that way is the safe direction.
    text = fold(label_text) + " "
    found = set()
    for allergen, words in ALLERGEN_WORDS:
        if any(w in text for w in words):
            found.add(allergen)
            if allergen is Allergen.PEANUTS:
                text = text.replace("zemesriekst", "")
    return frozenset(found)


def name_matches(name: str, match_any: tuple[str, ...], exclude: tuple[str, ...]) -> bool:
    name = fold(name)
    return (not match_any or any(w in name for w in match_any)) and not any(w in name for w in exclude)
