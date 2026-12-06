from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parent

INGREDIENTS_FILE = PACKAGE_DIR / "data" / "ingredients.json"
RECIPES_FILE = PACKAGE_DIR / "data" / "recipes.json"
STE_VOCABULARY_FILE = PACKAGE_DIR / "data" / "ste_vocabulary.json"

DATA_DIR = PROJECT_ROOT / "data"
PRICES_DIR = DATA_DIR / "prices"
SAMPLE_PRICES_FILE = PRICES_DIR / "sample_prices.json"
DEFAULT_DB_PATH = DATA_DIR / "meal_plans.db"

STALE_AFTER_DAYS = 7

STORES = {"maxima": "Maxima", "rimi": "Rimi"}
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

ALLERGY_WARNING = (
    "Allergens are filtered using a simplified ingredient list and whatever the shops "
    "publish online, which can be wrong or out of date. Always check the label "
    "before you buy or eat anything."
)

# Shown above the recipes. Written in STE like the steps: a command, then the risk (rules 7.2 and 7.3).
BURN_WARNING = "Use oven gloves when you touch hot pans and oven trays. Hot surfaces can burn you."
