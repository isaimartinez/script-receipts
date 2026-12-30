import json
import shutil

import pytest

from receipts import evaluate, ledger, llm
from receipts.check import Split, Verdict, Words
from receipts.evaluate import NotFrozen, cause, freeze, items, must_be_frozen, summary, to_review, upper_bound
from receipts.script import End


def test_the_set_has_what_the_design_says() -> None:
    chosen = items()
    count = lambda **k: sum(all(getattr(i, a) == b for a, b in k.items()) for i in chosen)  # noqa: E731
    assert (len(chosen), count(group="main", label="true"), count(group="main", label="false")) == (
        60,
        20,
        20,
    )
    assert [count(group="main", changed=c) for c in ("date", "figure", "name")] == [7, 7, 6]
    assert [count(group="hard", hard_kind=k) for k in ("not_in_source", "quote_does_not_back")] == [5, 5]
    assert count(group="tuning") == 10 and len({i.id for i in chosen}) == 60
    assert len({i.id for i in to_review(chosen)}) == 10 and all(
        i.group != "tuning" for i in to_review(chosen)
    )


@pytest.mark.parametrize(
    ("errors", "of", "bound"), [(0, 20, 0.139), (1, 20, 0.216), (0, 10, 0.259), (20, 20, 1)]
)
def test_the_bound_is_the_known_one(errors, of, bound) -> None:
    assert upper_bound(errors, of) == pytest.approx(bound, abs=0.001)


@pytest.fixture
def folder(tmp_path):
    shutil.copy("eval/set.json", tmp_path / "set.json")
    return tmp_path


def test_the_fifty_do_not_run_before_a_person_reviews_ten(folder) -> None:
    with pytest.raises(NotFrozen, match="review ten"):
        evaluate.run("main", "receipts", folder=folder)
    chosen = items(folder)
    good = {i.id: "ok" for i in to_review(chosen)}
    with pytest.raises(NotFrozen, match="not reviewed yet"):
        freeze(chosen, dict(list(good.items())[:9]), "test", folder)
    with pytest.raises(NotFrozen, match="the year is wrong"):
        freeze(chosen, good | {next(iter(good)): "the year is wrong"}, "test", folder)
    freeze(chosen, good, "test", folder)
    must_be_frozen(chosen, folder)


def test_a_frozen_set_that_changes_has_to_be_reviewed_again(folder) -> None:
    chosen = items(folder)
    freeze(chosen, {i.id: "ok" for i in to_review(chosen)}, "test", folder)
    data = json.loads((folder / "set.json").read_text())
    next(i for i in data["items"] if i["group"] == "main")["text"] += " Sí."
    (folder / "set.json").write_text(json.dumps(data))
    with pytest.raises(NotFrozen, match="changed after"):
        must_be_frozen(items(folder), folder)


def spans(documents: list[str], quotes: list[str], verdict: str = "not_stated") -> list[dict]:
    found = {f"retrieval.documents.{n}.document.content": d for n, d in enumerate(documents)}
    said = json.dumps(
        {"supports": [{"fragment": 1, "quote": q} for q in quotes], "denies": [], "verdict": verdict}
    )
    return [{"name": "search", "attributes": found}, {"name": "verify", "attributes": {"output.value": said}}]


def test_the_causes() -> None:
    item = next(i for i in items() if i.id == "t03")
    quote = item.evidence[0].ocr_quote
    assert cause(item, spans(["something else"], [])) == "not_found"
    assert cause(item, spans([f"Before. {quote}. After."], ["Before"])) == "not_used"
    assert cause(item, spans([f"Before. {quote}. After."], ["many of its 35 bridges"])) == "misread"
    item.label = "true"
    backed = spans([f"Before. {quote}. After."], ["many of its 35 bridges"], "supported")
    assert cause(item, backed) == "refused_by_code"


def test_a_run_saves_each_result_and_does_not_pay_twice(conn, add, tmp_path, monkeypatch) -> None:
    add("usgs-b965d", "This dirt road has 35 bridges.")
    conn.commit()
    calls = []

    def ask(purpose, shape, system, message, **_):
        calls.append(purpose)
        if len(calls) > 8:
            raise ledger.SpendLimit("it does not fit")
        value = (
            Split(facts=["x"], searches=[], no_fact=None)
            if shape is Split
            else Verdict(
                why="", supports=[Words(fragment=1, quote="This dirt road")], denies=[], verdict="supported"
            )
        )
        return llm.Answer(value, 0, ledger.Tokens())

    monkeypatch.setattr(llm, "ask", ask)
    end, _, first = evaluate.run("tuning", "receipts", out=tmp_path, workers=1)
    assert end is End.NO_BUDGET and 0 < len(first) < 10
    calls[:] = []
    _, _, second = evaluate.run("tuning", "receipts", out=tmp_path, workers=1)
    assert len(second) > len(first) and second[: len(first)] == first
    chosen = [i for i in items() if i.group == "tuning"]
    told = summary("tuning", "receipts", second, chosen)
    assert told["false"]["of"] + told["true"]["of"] == len(second)
