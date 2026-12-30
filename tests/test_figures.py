import pytest

from receipts.figures import figures, has_data, lost_in_split, missing, months, names


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("En 1943 nació", {"1943"}),
        ("mil novecientos cuarenta y tres", {"1943"}),
        ("Estuvo activo nueve años", {"9"}),
        ("nine-year eruption", {"9"}),
        ("trescientos treinta y seis metros", {"336"}),
        ("1,895 people and 24.8 km2", {"1895", "24.8"}),
        ("dos mil quinientos pesos", {"2500"}),
        ("4 mil personas", {"4000"}),
        ("1.38 million tons", {"1380000"}),
        ("two hundred and fifty feet", {"250"}),
        ("twenty-four hours", {"24"}),
        ("treinta y una casas", {"31"}),
        ("un volcán en un campo", set()),
        ("a man and one woman", set()),
        ("dos, tres o cuatro días", {"2", "3", "4"}),
        ("on April24, 1944", {"24", "1944"}),
        ("336m high", {"336"}),
        ("Par1cutin", set()),
        ("in l943", set()),
        ("from 10-20 meters", {"10", "20"}),
        ("a las 16:30", {"16", "30"}),
        ("a hundred meters", {"100"}),
        ("cien metros", {"100"}),
        ("mil metros", {"1000"}),
        ("creció 30 y 40 metros", {"30", "40"}),
        ("cinco y seis", {"5", "6"}),
    ],
)
def test_figures(text: str, expected: set[str]) -> None:
    assert figures(text) == expected


def test_months() -> None:
    assert months("el 20 de febrero") == months("February 20") == months("Feb. 20") == {2}
    assert months("it may rain") == set() and months("in May 1943") == {5}


def test_names() -> None:
    assert names("Está en Michoacán. Dionisio Pulido lo vio en febrero.") == {"michoacan", "pulido"}


@pytest.mark.parametrize(
    ("fact", "quotes", "expected"),
    [
        ("Estuvo activo nueve años", ["ended 9 years later"], []),
        ("Nació el 20 de febrero de 1943", ["on the 20th of February 1943"], []),
        ("Nació el 21 de febrero de 1943", ["on the 20th of February 1943"], ["21"]),
        ("Nació el 20 de marzo de 1943", ["on the 20th of February 1943"], ["march"]),
        ("Nació el 20 de febrero de 1943", ["On February 20", "the year 1943"], []),
        ("Mide 424 metros", [], ["424"]),
    ],
)
def test_what_a_quote_does_not_have(fact: str, quotes: list[str], expected: list[str]) -> None:
    assert missing(fact, quotes) == expected


def test_a_split_that_loses_something_is_seen() -> None:
    sentence = "Estuvo activo nueve años, y llegó a los 424 metros en Michoacán."
    assert lost_in_split(sentence, ["Estuvo activo 9 años en Michoacán", "Llegó a 424 metros"]) == []
    assert lost_in_split(sentence, ["Estuvo activo nueve años"]) == ["424", "michoacan"]


def test_a_question_with_data_is_not_free() -> None:
    assert not has_data("¿Ya conocías esta historia?")
    assert has_data("¿Sabías que mide 424 metros?") and has_data("¿Conoces Michoacán?")
