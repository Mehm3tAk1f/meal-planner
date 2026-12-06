"""Checks recipe steps against ASD-STE100 Simplified Technical English, Issue 9.

data/ste_vocabulary.json lists the words the recipes are allowed to use: approved
words from the STE dictionary, technical nouns (foods, kitchen tools, units, colors)
and one technical verb, "cook".

Rules this file can check:
  1.1  only approved words, technical nouns and technical verbs
  3.5  -ing forms only inside a technical noun
  4.2  no contractions
  5.1  no more than 20 words in a sentence
  5.3  instructions start with a verb in the imperative
  5.4  a condition in front of a command ends with a comma
  8.1  no semicolons

It cannot tell whether an approved word is used with its approved meaning, or whether
a sentence holds one instruction (rule 5.2). Those were checked by reading.
"""

import json
import re
from functools import cache
from pathlib import Path

from . import config

MAX_WORDS = 20
LONGEST_TECHNICAL_NOUN = 3  # rule 2.1: no more than three words in a noun cluster
CONDITIONS = ("if", "when")

WORD = re.compile(r"[A-Za-z°][A-Za-z°'-]*|\d+(?:\.\d+)?")


class Vocabulary:
    def __init__(self, data: dict):
        approved = data["approved"]
        self.verbs = set(approved["verbs"]) | set(data["technical_verbs"])
        self.nouns = set(approved["nouns"])
        self.words = set().union(*approved.values()) | self.verbs
        self.forms: dict[str, str] = data["forms"]
        self.technical_nouns = {
            noun.lower() for group in data["technical_nouns"].values() for noun in group
        }
        self.instead: dict[str, str] = data["instead"]

    @classmethod
    def load(cls, path: Path) -> "Vocabulary":
        return cls(json.loads(path.read_text(encoding="utf-8")))

    def is_technical_noun(self, words: list[str]) -> bool:
        *first, last = words
        return any(" ".join([*first, form]) in self.technical_nouns for form in singulars(last))

    def knows(self, word: str) -> bool:
        if word in self.words or self.forms.get(word) in self.words:
            return True
        return any(form in self.nouns for form in singulars(word))


@cache
def vocabulary() -> Vocabulary:
    return Vocabulary.load(config.STE_VOCABULARY_FILE)


def singulars(word: str) -> list[str]:
    forms = [word]
    if word.endswith("ies"):
        forms.append(word[:-3] + "y")
    if word.endswith("es"):
        forms.append(word[:-2])
    if word.endswith("s"):
        forms.append(word[:-1])
    return forms


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=\.)\s+", text.strip()) if s]


def check(text: str, command: bool = True, vocab: Vocabulary | None = None) -> list[str]:
    """Everything wrong with `text`, one message per problem. An empty list means it passes.

    With command=True every sentence must be an instruction, which is what a recipe
    step is. Use command=False for a sentence that explains, such as the second half
    of a warning.
    """
    vocab = vocab or vocabulary()
    problems = []
    for sentence in sentences(text):
        problems += _check_sentence(sentence, command, vocab)
    return problems


def _check_sentence(sentence: str, command: bool, vocab: Vocabulary) -> list[str]:
    problems = []
    words = WORD.findall(sentence)
    if len(words) > MAX_WORDS:
        problems.append(f"{len(words)} words, more than {MAX_WORDS} (rule 5.1): {sentence}")
    if ";" in sentence:
        problems.append(f"semicolon (rule 8.1): {sentence}")
    if not sentence.endswith("."):
        problems.append(f"no full stop at the end: {sentence}")
    if command and words:
        problems += _check_command(sentence, words, vocab)

    i = 0
    while i < len(words):
        for size in range(LONGEST_TECHNICAL_NOUN, 0, -1):
            chunk = [w.lower() for w in words[i : i + size]]
            if len(chunk) == size and vocab.is_technical_noun(chunk):
                i += size
                break
        else:
            word = words[i].lower()
            i += 1
            if word[0].isdigit() or vocab.knows(word):
                continue
            if word in vocab.instead:
                problems.append(f'"{word}" is not an approved word, write "{vocab.instead[word]}" (rule 1.1)')
            elif "'" in word:
                problems.append(f'"{word}" is a contraction (rule 4.2)')
            elif word.endswith("ing"):
                problems.append(f'"{word}": -ing forms only inside a technical noun (rule 3.5)')
            else:
                problems.append(f'"{word}" is not in the word list (rule 1.1)')
    return problems


def _check_command(sentence: str, words: list[str], vocab: Vocabulary) -> list[str]:
    first = words[0].lower()
    if first in CONDITIONS:
        _, comma, command = sentence.partition(",")
        if not comma:
            return [f"put a comma between the condition and the command (rule 5.4): {sentence}"]
        first = (WORD.findall(command) or [""])[0].lower()
    if first in vocab.verbs:
        return []
    return [f'start with a command, not "{first}" (rule 5.3): {sentence}']
