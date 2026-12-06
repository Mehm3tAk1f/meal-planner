from enum import Enum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, PlainSerializer, computed_field


class Diet(str, Enum):
    # Least to most restrictive. An ingredient tagged "vegan" fits every diet.
    OMNIVORE = "omnivore"
    PESCATARIAN = "pescatarian"
    VEGETARIAN = "vegetarian"
    VEGAN = "vegan"

    def allows(self, ingredient_diet: "Diet") -> bool:
        order = list(Diet)
        return order.index(ingredient_diet) >= order.index(self)

    @property
    def label(self) -> str:
        return "No restrictions" if self is Diet.OMNIVORE else self.value.capitalize()


class Goal(str, Enum):
    HEALTHY = "healthy"
    BUILD_MUSCLE = "build_muscle"
    LOSE_WEIGHT = "lose_weight"

    @property
    def label(self) -> str:
        return {"healthy": "Be healthy", "build_muscle": "Build muscle", "lose_weight": "Lose weight"}[self.value]


class Allergen(str, Enum):
    # The 14 allergens EU labelling rules require shops to declare.
    GLUTEN = "gluten"
    MILK = "milk"
    EGGS = "eggs"
    PEANUTS = "peanuts"
    TREE_NUTS = "tree_nuts"
    SOY = "soy"
    FISH = "fish"
    CRUSTACEANS = "crustaceans"
    MOLLUSCS = "molluscs"
    SESAME = "sesame"
    CELERY = "celery"
    MUSTARD = "mustard"
    SULPHITES = "sulphites"
    LUPIN = "lupin"

    @property
    def label(self) -> str:
        return self.value.replace("_", " ").capitalize()


class MealType(str, Enum):
    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    DINNER = "dinner"


# Sorted on the way out so saved files don't change between runs.
Allergens = Annotated[
    frozenset[Allergen],
    PlainSerializer(lambda s: sorted(a.value for a in s), return_type=list[str]),
]


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Nutrition(Frozen):
    kcal: float = 0
    protein: float = 0
    carbs: float = 0
    fat: float = 0
    fiber: float = 0

    def scaled(self, factor: float) -> "Nutrition":
        return Nutrition(**{k: round(v * factor, 1) for k, v in self})

    def __add__(self, other: "Nutrition") -> "Nutrition":
        return Nutrition(**{k: round(v + getattr(other, k), 1) for k, v in self})


class Ingredient(Frozen):
    key: str
    name: str
    unit: Literal["g", "ml"] = "g"  # amounts are grams, or ml for drinks and oil
    category: str
    diet: Diet
    allergens: Allergens = frozenset()
    nutrition: Nutrition  # per 100 g
    pantry: bool = False  # oil, soy sauce: left off the list if the user has them
    search: dict[str, str] = {}  # store -> search query
    match_any: tuple[str, ...] = ()  # a product name must contain one of these...
    exclude: tuple[str, ...] = ()  # ...and none of these
    piece_g: float | None = None  # for things sold by the piece, like eggs


class Recipe(Frozen):
    key: str
    name: str
    meal: MealType
    minutes: int = 20
    ingredients: dict[str, float]  # ingredient key -> grams in one standard portion
    steps: tuple[str, ...] = ()


class Product(Frozen):
    store: str
    ingredient: str
    product_id: str
    name: str
    price_eur: float  # for one pack
    pack_g: float
    url: str = ""
    allergens: Allergens = frozenset()
    allergens_text: str = ""
    nutrition: Nutrition | None = None  # per 100 g, only when scraped with --details

    @property
    def price_per_kg(self) -> float:
        return round(self.price_eur / self.pack_g * 1000, 2)


class UserProfile(Frozen):
    budget_eur: float
    diet: Diet = Diet.OMNIVORE
    goal: Goal = Goal.HEALTHY
    allergens: Allergens = frozenset()
    stores: tuple[str, ...] = ("maxima", "rimi")
    weight_kg: float = 70
    has_pantry_staples: bool = True


class PlannedMeal(BaseModel):
    day: int  # 0 is Monday
    meal: MealType
    recipe_key: str
    recipe_name: str
    portion: float
    nutrition: Nutrition
    ingredients: dict[str, float]
    steps: list[str] = []


class ShoppingItem(BaseModel):
    store: str
    ingredient: str
    ingredient_name: str
    product_name: str
    product_url: str = ""
    unit: str = "g"
    packs: int
    pack_g: float
    pack_price_eur: float
    needed_g: float

    @computed_field
    @property
    def cost_eur(self) -> float:
        return round(self.packs * self.pack_price_eur, 2)

    @property
    def leftover_g(self) -> float:
        return round(self.packs * self.pack_g - self.needed_g, 1)


class MealPlan(BaseModel):
    schema_version: Literal[1] = 1
    name: str = ""
    created_at: str = ""
    profile: UserProfile
    targets: Nutrition  # per day
    prices_source: str = ""
    prices_date: str = ""
    warnings: list[str] = []
    meals: list[PlannedMeal]
    shopping_list: list[ShoppingItem]

    @computed_field
    @property
    def total_cost_eur(self) -> float:
        return round(sum(i.cost_eur for i in self.shopping_list), 2)

    @property
    def within_budget(self) -> bool:
        return self.total_cost_eur <= self.profile.budget_eur

    def cost_by_store(self) -> dict[str, float]:
        totals: dict[str, float] = {}
        for item in self.shopping_list:
            totals[item.store] = round(totals.get(item.store, 0) + item.cost_eur, 2)
        return totals

    def daily_nutrition(self) -> list[Nutrition]:
        days = [Nutrition() for _ in range(max((m.day for m in self.meals), default=-1) + 1)]
        for m in self.meals:
            days[m.day] = days[m.day] + m.nutrition
        return days
