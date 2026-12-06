# Meal planner

Plans a week of breakfasts, lunches and dinners for one person on a fixed grocery
budget, using prices from Maxima and Rimi. You set a budget, a goal (be healthy,
build muscle or lose weight), a diet and any allergies. It picks 21 meals, sizes
the portions to a calorie target and gives you a shopping list for each shop.

![A planned week](docs/screenshot.png)

## Running it

```
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

It ships with sample prices in `data/prices/sample_prices.json`, so it works
before you scrape anything. **These are hand-made placeholder prices, not real
shop prices.** They're in the right ballpark for Riga in December 2026, but no
product, price or pack size in that file was copied from a shop. Plans made with
them say so. Refresh the prices (below) before you trust a total. Every plan you make is saved to
`data/meal_plans.db`, which stays on your machine (it's in `.gitignore`). Plans
can be exported to JSON and imported again.

## Getting real prices

There are two ways, and both run the same scraper.

**In the app.** When the newest price file is more than 7 days old, or you're
still on the sample prices, the app shows "Prices are X days old" with a
**Refresh prices** button. There's also one in the Prices tab. The scrape runs in
the background with a progress bar, and the app keeps using the old prices until
it finishes. The new file then becomes the default in the sidebar. The app never
scrapes on its own when it starts, because a full scrape takes a few minutes and
asking the shops on every start is a good way to get blocked.

If a shop blocks the scrape, can't be reached or returns nothing, no file is
written and the old prices stay in use. The app says which shop failed, and
"What went wrong" shows the actual error. A refresh where only one shop answered
counts as a failure, because a file with only Rimi in it would quietly drop
Maxima from your plans. Only one refresh runs at a time, even with the app open
in several tabs. The 7 days is `STALE_AFTER_DAYS` in `mealplanner/config.py`.

**From the command line.**

```
python -m mealplanner.scrapers
```

For each of the 43 ingredients this searches both shops, keeps the three
products that are cheapest per kg, and writes `data/prices/<date>_prices.json`.
It takes a few minutes because it waits 1.5 s between requests. The app uses the
newest file by default, and older ones stay selectable in the sidebar.

Run it on your own computer. Both shops block requests coming from cloud servers,
so on Streamlit Community Cloud or similar the refresh button will always fail
(safely) and you'll stay on whatever prices you deployed with. If 5 requests in a
row to one shop fail, the scraper stops asking that shop.

Some flags: `--stores rimi` for one shop, `--only oats milk -v` to try a couple
of ingredients first, `--details` to also open product pages for nutrition and
allergen text (slower), and `--debug-dir debug_html` to keep any page that fails
to parse.

If an ingredient finds nothing, or the wrong thing (smoked chicken instead of
fillet), change its `search`, `match_any` or `exclude` values in
`mealplanner/data/ingredients.json`. Match words are lowercase with the Latvian
accents removed, so `kūpināts` is written `kupin`.

How the pages are read, as of December 2026: Maxima puts its data in the page
as JSON (`window.__remixContext`), and product pages include nutrients and an
allergen text. Rimi's search results are HTML cards with a JSON attribute holding
the id, name and price. Its product details are HTML inside a JavaScript object.
Either shop can change this at any time, and that's the most likely way for the
scraper to break.

## How the planner picks meals

The code is in `mealplanner/planner.py`. First it drops recipes that break the
diet or allergies, or that need something the chosen shops don't sell. Each
remaining recipe is scaled toward the calorie target for that meal, in quarter
portions. Then it fills the week slot by slot with the recipe that scores best on

```
nutrition score - cost weight * extra cost - repeat penalty
```

Extra cost counts whole packs. If Monday's dinner opened a 500 g bag of lentils
and used 60 g, lentils on Wednesday cost nothing extra. That's how it keeps the
bill down without serving the same meal every day.

It runs this for several cost weights and keeps the best plan under budget. If
none fits, recipes may repeat more often, and then single meals get swapped for
cheaper ones. If that still isn't enough, you get the cheapest week it found and
a note saying how far over budget it is. With the sample prices, that floor is
about €35 to €38 a week at 2,100 kcal a day.

The calorie and protein targets are simple per-kg rules, such as 1.8 g of
protein per kg of body weight for building muscle. They're estimates, not
dietary advice.

## Recipe steps

The preparation steps are written in ASD-STE100 Simplified Technical English,
Issue 9 (January 2025), the controlled English that started in aircraft
maintenance manuals. That means one instruction per sentence, no more than 20
words in a sentence, commands in the imperative, and only words that the STE
dictionary approves or that are technical nouns. "Simmer the oats in the milk
for 4-5 minutes, stirring" became "Cook the mixture on moderate heat for 5
minutes and mix it regularly."

STE was made for maintenance manuals, and its dictionary has no cooking verbs.
"Fry", "boil", "simmer" and "bake" are missing, and "stir", "pour" and "spread"
are rejected, with "mix", "put" and "apply" as the approved words. Rule 1.12
allows technical verbs for a subject field, so this project declares exactly
one: "cook". Foods, kitchen tools, units and colors are technical nouns, and
spellings are American, as rule 1.14 asks.

`mealplanner/data/ste_vocabulary.json` lists every word the steps may use, and
`tests/test_ste.py` runs the checker in `mealplanner/ste.py` over all of them.
It checks the word list, sentence length, the imperative, -ing forms,
contractions and semicolons, and it tells you what to write instead of the usual
suspects ("simmer" becomes "cook ... on low heat"). It can't tell whether a word
is used with its approved meaning or whether a sentence holds one instruction,
so those were checked by reading. The word list was checked against an
unofficial copy of the Issue 9 dictionary (the `biz-dfch-asdste100vocab`
package), not the official one from ASD, so read it as close to STE rather than
certified.

Steps are written for the basic recipe. When a meal is scaled up or down, the
ingredient list shows the scaled amounts and the water in the steps is scaled
too, rounded to 10 ml.

## Swapping a meal with a language model

This part is optional, and everything else works without it. Under the plan
there's a "Swap a meal" form. Pick a meal, tick anything to leave out, add a note
such as "no oven", and a language model suggests a different recipe. Without a
key the button stays greyed out and says the LLM key is not configured.

To turn it on, copy `.env.example` to `.env` and put a key in `LLM_API_KEY`.
`.env` is in `.gitignore`, so the key stays on your machine. The default is
Google's Gemini (`gemini-3.8-flash`), which has a free tier: get a key at
https://aistudio.google.com/apikey. As of December 2026 Google doesn't publish
the free limits in one table, so check yours in AI Studio. Outside the EU, UK and
Switzerland, Google may use free-tier prompts to improve its products. The prompt
holds only the meal, the ingredients you can use and your note.

The client is the `openai` package pointed at an OpenAI-compatible URL, so other
providers work by changing `LLM_BASE_URL` and `LLM_MODEL` in `.env`. Groq has a
free plan too. Ollama runs models on your own computer for free, with no key
(any non-empty value works); `.env.example` has the settings for it.

The model isn't trusted with anything that matters. The code is in
`mealplanner/swap.py`. The prompt lists only the ingredients that fit your diet,
allergies and shops, and asks for JSON with a name, grams per ingredient and
steps. The answer is then checked:

- it must parse into the `Suggestion` pydantic model (2 to 10 ingredients, 1 to 600 g each, at most 8 steps),
- every ingredient must be a key from `ingredients.json` that passes the same diet, allergen and shop filters as the planner,
- nothing you ticked under "Leave out" may appear,
- every step must pass the STE checker,
- calories come from our own nutrition data, and once the portion is scaled like any other meal it must be within 35% of the meal's target.

Any extra numbers the model sends, like its own calorie count or price, are
ignored. If the answer fails, the list of problems goes back to the model and it
gets three tries in total. If all three fail, you see what was wrong with each,
and the plan stays as it was. A passing recipe is shown with its calories and
what the week would cost with it, which comes from redoing the shopping list
(`Planner.swap_meal`). "Use this swap" saves it as a new plan, so the old one is
still there.

What the checks can't catch: whether the recipe tastes good, whether the steps
actually cook the food, or whether the note was followed. Read the recipe.

## Allergies

Recipes are filtered using allergen tags on each ingredient, plus whatever
allergen text the shops publish if you scrape with `--details`. That data can be
wrong or out of date, so whenever an allergy is set, the app tells you to check
the label. Do check it.

## Layout

```
app.py                Streamlit entry point
mealplanner/
  models.py           pydantic models: ingredients, recipes, products, plans
  catalog.py          loads ingredients, recipes and price files
  nutrition.py        targets and meal scoring
  ste.py              checks the recipe steps against Simplified Technical English
  planner.py          the planner and the shopping list
  storage.py          SQLite storage, JSON import and export
  refresh.py          how old the prices are, and the background refresh
  swap.py             asks a language model for a different meal and checks the answer
  scrapers/           Maxima and Rimi, plus the command line in runner.py
  ui/                 sidebar, plan page, meal swap, saved plans, prices, refresh banner, CSS
  data/               ingredients.json, recipes.json, ste_vocabulary.json
data/prices/          price files
tests/                pytest, with trimmed copies of shop pages in fixtures/
```

## Tests

```
pytest
```

The scraper tests run against trimmed copies of real Maxima and Rimi pages, so
they check the parsing but not whether the sites still look like that. The swap
tests use a fake model that returns prepared answers, so they need no key and no
network. The refresh tests fake the shops too, so they check what happens when a
shop is blocked or the scraper crashes without contacting either shop.

## Not done yet

- Discounts are taken at face value. Nothing checks when a promotion ends.
- Nutrition uses typical values for each ingredient, not the exact product.
- Lunch is never last night's leftovers, even though that's how most people cook.
- There are only 37 recipes, which is why cheap weeks repeat meals.
