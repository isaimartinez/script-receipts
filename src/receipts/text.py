"""The two copies of a page: as it was read, and corrected.

Correcting only touches letters and spaces. It never touches a digit, and `correct` checks that itself.
A figure that looks badly read is not fixed: it is reported, and a person looks at the page.
"""

import re
import unicodedata
from collections.abc import Mapping
from itertools import pairwise

from pydantic import BaseModel

LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl"}
# Marks that a PDF leaves where a word was cut at the end of a line.
CUT = "\x02\u00ad\u2010\ufffe\uffff"
LETTER = r"[^\W\d_]"

SUSPECT = re.compile(
    r"""
      (?<!\w)[lIO|]\d{2,}            # l943
    | \d[lIOoS|](?=[\d.,;:)\s]|$)   # 194l, 20O
    | \d[A-Za-z~^{}|\\*]{1,2}\d      # 1M3, 2~6
    | \d\s*[~{}|\\]                  # 1 ~
    | [~{}|\\]\s*\d
    | (?<![\d.,])\d\s\d{1,3}(?![\d.,]*\d)  # 4 7
    | \d[;:]\d(?!\d)                 # 19:4
    """,
    re.VERBOSE,
)


class Suspect(BaseModel):
    """A figure that was probably read badly, and where it is in the corrected text."""

    start: int
    end: int
    text: str


def digits(text: str) -> str:
    return "".join(c for c in text if c.isnumeric())


def correct(original: str, fixes: Mapping[str, str] | None = None) -> str:
    """Joins cut words and repairs letters. `fixes` are of one source, such as a name always read badly."""
    text = unicodedata.normalize("NFC", original)
    for bad, good in LIGATURES.items():
        text = text.replace(bad, good)
    text = re.sub(rf"({LETTER})[{CUT}-]\s*\n\s*(?={LETTER})", r"\1", text)
    text = re.sub(rf"({LETTER})[{CUT}](?={LETTER})", r"\1", text)
    text = re.sub(rf"[{CUT}]", "-", text)
    text = re.sub(rf"(?<={LETTER})\{{(?={LETTER})", "í", text)  # Geolog{a
    for bad, good in (fixes or {}).items():
        if digits(bad) or digits(good):
            raise ValueError(f"a fix cannot have a figure: {bad!r} -> {good!r}")
        text = re.sub(rf"(?<!\w){re.escape(bad)}(?!\w)", good, text)
    text = re.sub(r"[ \t\r\f\v\u00a0]*\n[ \t\r\f\v\u00a0]*", "\n", text)
    text = re.sub(r"\n{2,}", "\x00", text)
    text = re.sub(r"\s+", " ", text).replace("\x00", "\n\n").strip()
    if digits(text) != digits(original):
        raise ValueError("the correction changed a figure")
    return text


def suspects(corrected: str) -> list[Suspect]:
    """The figures to look at. A figure that was read as another good figure cannot be seen from here."""
    found: list[Suspect] = []
    for match in SUSPECT.finditer(corrected):
        start, end = match.span()
        while start > 0 and not corrected[start - 1].isspace():
            start -= 1
        while end < len(corrected) and not corrected[end].isspace():
            end += 1
        if found and start < found[-1].end:
            found[-1] = Suspect(start=found[-1].start, end=end, text=corrected[found[-1].start : end])
        else:
            found.append(Suspect(start=start, end=end, text=corrected[start:end]))
    return found


def fold(text: str) -> str:
    """For comparing and searching: no accents, no capitals, one kind of quote and of dash."""
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    text = text.translate(str.maketrans({"“": '"', "”": '"', "’": "'", "‘": "'", "–": "-", "—": "-"}))
    return re.sub(r"\s+", " ", text.casefold()).strip()


DASHES = "-‐‑–—"
SKIP = re.compile(rf"""[\s"'“”‘’{re.escape(DASHES)}]+""")


def _comparable(text: str) -> tuple[str, list[int]]:
    """The text with no spaces, dashes or quotes, and where each character came from.

    Between two figures the gap stays, because "4 7" is not "47" and "10-20" is not "1020".
    """
    chars: list[str] = []
    where: list[int] = []
    index = 0
    while index < len(text):
        gap = SKIP.match(text, index)
        if gap:
            end = gap.end()
            if index > 0 and end < len(text) and text[index - 1].isdigit() and text[end].isdigit():
                chars.append("-" if any(c in DASHES for c in gap.group()) else " ")
                where.append(index)
            index = end
            continue
        for char in fold(text[index]) or text[index]:
            chars.append(char)
            where.append(index)
        index += 1
    return "".join(chars), where


def find_quote(quote: str, corrected: str) -> tuple[int, int] | None:
    """Where a quote is in a page. Accents, capitals, spaces and hyphens can differ, and digits cannot."""
    target, _ = _comparable(quote.strip())
    if not target:
        return None
    haystack, where = _comparable(corrected)
    at = haystack.find(target)
    while at >= 0:
        end = at + len(target)
        # A quote cannot start or end in the middle of a figure: "43" is not in "1943".
        cut_before = target[0].isdigit() and at > 0 and haystack[at - 1].isdigit()
        cut_after = target[-1].isdigit() and re.match(r"[.,]?\d", haystack[end : end + 2]) is not None
        if not cut_before and not cut_after:
            return where[at], where[end - 1] + 1
        at = haystack.find(target, at + 1)
    return None


def split(corrected: str, size: int = 900) -> list[tuple[int, int]]:
    """Pieces of a page, cut between sentences. Each one repeats the last sentence of the one before."""
    marks = [m.end() for m in re.finditer(r"(?<=[.!?;:])\s+(?=\S)|\n\n", corrected)]
    limits = [0, *marks, len(corrected)]
    sentences: list[tuple[int, int]] = []
    for start, end in pairwise(limits):
        while end - start > size:
            cut = corrected.rfind(" ", start, start + size)
            cut = cut + 1 if cut > start else start + size
            sentences.append((start, cut))
            start = cut
        if corrected[start:end].strip():
            sentences.append((start, end))
    pieces: list[tuple[int, int]] = []
    first = 0
    while first < len(sentences):
        last = first
        while last + 1 < len(sentences) and sentences[last + 1][1] - sentences[first][0] <= size:
            last += 1
        pieces.append((sentences[first][0], sentences[last][1]))
        if last + 1 >= len(sentences):
            break
        first = last if last > first else last + 1
    return pieces


def as_seen(words: str, seen: Mapping[str, str]) -> str:
    """The same words, with the doubtful figures that a person already looked at."""
    for read_as, really in seen.items():
        words = words.replace(read_as, really)
    return words
