"""The figures, months and names of a text, in Spanish or in English, so they can be compared.

"Nueve años" and "9 years" have the same figure. This is code and not a model, so it does not guess:
what it cannot match is not backed.
"""

import re
from decimal import Decimal

from receipts.text import fold

UNITS = {
    "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10,
    "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15, "dieciseis": 16, "diecisiete": 17,
    "dieciocho": 18, "diecinueve": 19, "veinte": 20, "veintiun": 21, "veintiuno": 21, "veintiuna": 21,
    "veintidos": 22, "veintitres": 23, "veinticuatro": 24, "veinticinco": 25, "veintiseis": 26,
    "veintisiete": 27, "veintiocho": 28, "veintinueve": 29, "treinta": 30, "cuarenta": 40, "cincuenta": 50,
    "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90, "cien": 100, "ciento": 100,
    "doscientos": 200, "trescientos": 300, "cuatrocientos": 400, "quinientos": 500, "seiscientos": 600,
    "setecientos": 700, "ochocientos": 800, "novecientos": 900,
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}  # fmt: skip
UNITS |= {k[:-2] + "as": v for k, v in UNITS.items() if k.endswith("cientos")} | {"quinientas": 500}
ONES = {"un": 1, "uno": 1, "una": 1, "one": 1, "a": 1}  # only count with something next to them
SCALES = {
    "hundred": 100, "mil": 1000, "thousand": 1000, "millon": 10**6, "millones": 10**6, "million": 10**6,
    "millions": 10**6,
}  # fmt: skip
MONTHS = (
    ("enero", "january", "jan", "ene"), ("febrero", "february", "feb"), ("marzo", "march", "mar"),
    ("abril", "april", "apr", "abr"), ("mayo", "may"), ("junio", "june", "jun"), ("julio", "july", "jul"),
    ("agosto", "august", "aug", "ago"), ("septiembre", "setiembre", "september", "sept", "sep"),
    ("octubre", "october", "oct"), ("noviembre", "november", "nov"), ("diciembre", "december", "dec", "dic"),
)  # fmt: skip
MONTH_OF = {name: number for number, names in enumerate(MONTHS, 1) for name in names}
# These are also common words, so they only count with a capital letter.
ALSO_WORDS = frozenset(("may", "march", "mar", "ago", "jan", "sep", "dec", "dic", "ene", "abr"))

NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
WORD = re.compile(r"[^\W\d_]+")
TOKEN = re.compile(rf"(?P<number>{NUMBER.pattern})|(?P<word>{WORD.pattern})|(?P<other>\S)")


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")


def figures(text: str) -> set[str]:
    """Each figure once, written plainly: {"1943", "24.8"}. A lonely "un" or "one" is not a figure."""
    found: set[str] = set()
    total, part, words = Decimal(0), Decimal(0), 0
    lonely = False

    def close() -> None:
        nonlocal total, part, words, lonely
        if words and not (lonely and words == 1):
            found.add(_plain(total + part))
        total, part, words, lonely = Decimal(0), Decimal(0), 0, False

    tokens = list(TOKEN.finditer(text))
    for index, token in enumerate(tokens):
        after = tokens[index + 1] if index + 1 < len(tokens) else None
        if token["number"]:
            close()
            before = text[max(0, token.start() - 3) : token.start()]
            glued_before = bool(before[-1:]) and before[-1].isalpha()
            glued_after = after is not None and after.start() == token.end() and after["word"] is not None
            # "Par1cutin", "l943" and "km2" have no figure. "336m" and "April24" have one with no space.
            if glued_before and (glued_after or len(before) < 3 or not before.isalpha()):
                continue
            value = Decimal(token["number"].replace(",", ""))
            if after is not None and after["word"] and fold(after["word"]) in SCALES and not glued_after:
                part, words = value, 2
                continue
            found.add(_plain(value))
            continue
        word = fold(token["word"] or token["other"])
        if word in SCALES and (words or word in ("mil", "thousand")):
            scale = SCALES[word]
            if scale == 100:
                part *= scale
            else:
                total += (part or 1) * scale
                part = Decimal(0)
            words, lonely = words + 1, False
        elif word in UNITS:
            value = Decimal(UNITS[word])
            # "treinta y seis" is one figure, and "dos, tres" are two.
            fits = part == 0 or (value < 10 and part % 10 == 0) or (value < 100 and part % 100 == 0)
            if words and (not fits or lonely):
                close()
            part += value
            words += 1
        elif word in ONES:
            if words and part and part % 10 == 0 and word != "a":
                part, words = part + 1, words + 1
            else:
                close()
                part, words, lonely = Decimal(1), 1, True
        elif word in ("y", "and", "-") and words and after is not None and after["word"]:
            follows = fold(after["word"])
            if follows not in UNITS and follows not in ONES:
                close()
            elif word == "y" and (part % 100 < 30 or UNITS.get(follows, 1) >= 10):
                close()
        else:
            close()
    close()
    return found


def months(text: str) -> set[int]:
    found = set()
    for match in WORD.finditer(text):
        word = fold(match.group())
        if word in MONTH_OF and (word not in ALSO_WORDS or match.group()[0].isupper()):
            found.add(MONTH_OF[word])
    return found


def marks(text: str) -> list[str]:
    """What the search compares: "nueve años de febrero" and "9 years of February" have the same ones."""
    return sorted(figures(text)) + sorted(f"month-{m}" for m in months(text))


def names(text: str) -> set[str]:
    """Words with a capital letter that do not start a sentence. Months are not names."""
    found = set()
    for match in WORD.finditer(text):
        word = match.group()
        before = text[: match.start()].rstrip(" \"'“”‘’¿¡(")
        starts = not before or before[-1] in ".!?:…"
        if word[0].isupper() and not starts and fold(word) not in MONTH_OF:
            found.add(fold(word))
    return found


def missing(fact: str, quotes: list[str]) -> list[str]:
    """The figures and months of a fact that none of its quotes has."""
    there = set().union(*(figures(q) for q in quotes))
    there_months = set().union(*(months(q) for q in quotes))
    lost = sorted(figures(fact) - there, key=Decimal)
    return lost + [MONTHS[m - 1][1] for m in sorted(months(fact) - there_months)]


def lost_in_split(sentence: str, facts: list[str]) -> list[str]:
    """What a sentence has and none of its facts has. If there is something, the split cannot be trusted."""
    joined = " . ".join(facts)
    words = {fold(m.group()) for m in WORD.finditer(joined)}
    return missing(sentence, facts) + sorted(names(sentence) - words)


def has_data(sentence: str) -> bool:
    """A figure, a month or a name: then it cannot be "no fact"."""
    return bool(figures(sentence) or months(sentence) or names(sentence))
