import json

import pytest

from mealplanner import config, ste


def test_every_recipe_step_passes(recipes):
    problems = [f"{r.key}: {p}" for r in recipes for step in r.steps for p in ste.check(step)]
    assert problems == []


def test_every_recipe_has_steps(recipes):
    assert all(r.steps for r in recipes)


def test_the_burn_warning_is_a_command_then_the_risk():
    command, risk = ste.sentences(config.BURN_WARNING)
    assert ste.check(command) == []
    assert ste.check(risk, command=False) == []


@pytest.mark.parametrize(
    "text, rule",
    [
        ("Stir the oats until they are soft.", "rule 1.1"),
        ("Add the oats and mix them, stirring.", "rule 3.5"),
        ("Don't add the oats.", "rule 4.2"),
        ("Put the oats, the milk, the banana, the walnuts, the berries and the peanut butter "
         "in a small pot and cook the mixture.", "rule 5.1"),
        ("The oats are soft.", "rule 5.3"),
        ("If the oats are soft add the milk.", "rule 5.4"),
        ("Add the oats; mix the oats.", "rule 8.1"),
        ("Add pepper.", "rule 1.1"),  # which pepper? "bell pepper" or "black pepper"
    ],
)
def test_catches(text, rule):
    assert any(rule in p for p in ste.check(text)), ste.check(text)


def test_conditions_and_plurals_pass():
    assert ste.check("If the tomatoes are cold, cook the tomatoes for 2 more minutes.") == []


def test_the_word_list_does_not_contradict_itself():
    data = json.loads(config.STE_VOCABULARY_FILE.read_text(encoding="utf-8"))
    vocab = ste.vocabulary()
    for word in data["instead"]:
        assert word not in vocab.words and word not in vocab.technical_nouns, word
    for noun in vocab.technical_nouns:
        assert len(noun.split()) <= ste.LONGEST_TECHNICAL_NOUN, noun  # rule 2.1
