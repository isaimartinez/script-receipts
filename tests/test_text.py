import pytest

from receipts import text


def test_joins_a_word_cut_at_the_end_of_a_line() -> None:
    assert text.correct("the erup-\ntion ended") == "the eruption ended"
    assert text.correct("the erup\ufffe\ntion ended") == "the eruption ended"
    assert text.correct("the erup\x02tion ended") == "the eruption ended"


def test_does_not_join_figures_at_the_end_of_a_line() -> None:
    assert text.correct("from 10-\n20 meters") == "from 10- 20 meters"
    assert text.correct("about 4\n7 meters") == "about 4 7 meters"


def test_repairs_letters_and_not_digits() -> None:
    assert text.correct("Geolog{a, corn ﬁeld") == "Geología, corn field"
    assert text.correct("m² and ½") == "m² and ½"
    assert text.correct("Parfcutin", {"Parfcutin": "Parícutin"}) == "Parícutin"


def test_a_fix_cannot_have_a_figure() -> None:
    with pytest.raises(ValueError, match="cannot have a figure"):
        text.correct("in 1948", {"1948": "1943"})


def test_a_correction_that_changes_a_figure_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(text, "LIGATURES", {"3": "8"})
    with pytest.raises(ValueError, match="changed a figure"):
        text.correct("in 1943")


@pytest.mark.parametrize(
    "words",
    ["in l943 it", "in 194l it", "a 2~6 inch", "about 1 ~ meters", "page 4 7.", "in 1M3 it", "19:4 x"],
)
def test_marks_a_figure_that_looks_badly_read(words: str) -> None:
    assert text.suspects(words)


@pytest.mark.parametrize(
    "words",
    [
        "on February 20, 1943, at 4 p. m.",
        "1,895 people",
        "24.8 km2 of land",
        "10-20 meters",
        "about 336 m high",
        "vol. 27, pp. 406-410",
        "at 16:30 it",
        "3 to 5 meters",
    ],
)
def test_does_not_mark_a_good_figure(words: str) -> None:
    assert text.suspects(words) == []


def test_a_quote_can_differ_in_accents_and_spaces() -> None:
    page = "The volcano Parícutin was born in a corn-field on February 20, 1943."
    assert text.find_quote("Paricutin was  born in a cornfield", page) is not None
    start, end = text.find_quote("“born in a corn field”", page) or (0, 0)
    assert page[start:end] == "born in a corn-field"


@pytest.mark.parametrize(
    ("quote", "page"),
    [
        ("1948", "in 1943"),
        ("43", "in 1943"),
        ("194", "in 1943"),
        ("47 meters", "about 4 7 meters"),
        ("1020 meters", "from 10-20 meters"),
        ("1020 meters", "from 10- 20 meters"),
        ("reached 1", "it reached 1,895 people"),
        ("reached 24", "it reached 24.8 km"),
        ("", "anything"),
    ],
)
def test_a_quote_cannot_differ_in_a_digit(quote: str, page: str) -> None:
    assert text.find_quote(quote, page) is None


def test_pieces_cover_the_page_and_are_not_too_long() -> None:
    page = " ".join(f"Sentence number {n} says something about the hill." for n in range(100))
    pieces = text.split(page, 300)
    assert all(b - a <= 300 for a, b in pieces)
    covered = {i for a, b in pieces for i in range(a, b)}
    assert all(i in covered for i, c in enumerate(page) if not c.isspace())
    assert pieces[1][0] < pieces[0][1]  # they share a sentence


def test_a_sentence_longer_than_a_piece_is_cut() -> None:
    pieces = text.split("word " * 500, 300)
    assert len(pieces) > 5 and all(b - a <= 300 for a, b in pieces)
