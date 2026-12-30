"""What a verdict is worth, what is corrected, and how a run ends."""

import psycopg
import pytest

from receipts import check, ledger, llm, search, sources, store, write
from receipts.check import Split, TwoSentences, Verdict, WholeScript, Words
from receipts.script import End, State, report
from receipts.write import Draft, DraftFact, DraftSentence, Queries

HIGH = "After one year it was 336 meters high."
TOWNS = "It buried two towns."


def yes(quote: str) -> Verdict:
    return Verdict(
        why="it says it", supports=[Words(fragment=1, quote=quote)], denies=[], verdict="supported"
    )


NO = Verdict(why="no fragment says it", supports=[], denies=[], verdict="not_stated")
FINE = WholeScript(clashes=[])


def sentence(text: str) -> DraftSentence:
    return DraftSentence(
        text=text, facts=[DraftFact(text=text, other_language="", fragments=[1])], no_fact=None
    )


def draft(*texts: str) -> list:
    return [Queries(queries=["volcano"]), Draft(title="El volcán", sentences=[sentence(t) for t in texts])]


A, B = "En un año llegó a 336 metros.", "Sepultó dos pueblos."


@pytest.fixture
def hill(conn, add):
    add("hill", f"{HIGH} {TOWNS}")


@pytest.fixture
def ready(conn, hill, model):
    model(*draft(A, B), yes(HIGH), yes(TOWNS), FINE)
    script = write.write(conn, "volcano")
    assert script.ready and script.run.end is End.COMPLETE
    return script


# 1. A verdict is only for what was checked.


def test_nothing_changed_so_nothing_is_checked_again(conn, ready, model) -> None:
    said = model()
    script = write.go_on(conn, store.load(conn, ready.id))
    assert script.ready and said == []


def test_changing_a_sentence_ends_its_verdict_and_not_the_other(conn, ready) -> None:
    ready.sentences[0].text = "En un año llegó a 336 metros de alto."
    store.save(ready)
    script = store.load(conn, ready.id)
    assert [s.state for s in script.sentences] == [State.NOT_CHECKED, State.SUPPORTED]
    assert "the sentence" in script.sentences[0].note and script.together is None
    with pytest.raises(store.ScriptError, match="1 not_checked"):
        store.storyboard(conn, script)


def test_changing_a_fact_by_hand_ends_the_verdict(conn, ready) -> None:
    ready.sentences[0].facts[0].text = "Mide 336 metros"
    store.save(ready)
    assert store.load(conn, ready.id).sentences[0].state is State.NOT_CHECKED


def test_a_state_written_by_hand_is_worth_nothing(conn, hill, model) -> None:
    model(*draft(A), NO, sentence(A), NO, sentence(A), NO, FINE)
    script = write.write(conn, "volcano")
    fact = script.sentences[0].facts[0]
    fact.state, fact.stamp = State.SUPPORTED, None
    store.save(script)
    assert store.load(conn, script.id).sentences[0].state is State.NOT_CHECKED


def test_changing_the_source_ends_the_verdict(conn, ready) -> None:
    conn.execute("UPDATE pages SET corrected = corrected || ' More words.' WHERE source_id = 'hill'")
    script = store.load(conn, ready.id)
    assert {s.state for s in script.sentences} == {State.NOT_CHECKED}
    assert "the source hill" in script.sentences[0].facts[0].why and "after it" in report(script)


def test_ending_the_approval_ends_the_verdict(conn, ready) -> None:
    sources.end_approval(conn, "hill")
    assert {s.state for s in store.load(conn, ready.id).sentences} == {State.NOT_CHECKED}


def test_a_new_source_that_talks_about_it_ends_the_verdict(conn, ready, add) -> None:
    add("other", "After one year it was only 200 meters high.")
    assert store.load(conn, ready.id).sentences[0].state is State.NOT_CHECKED


@pytest.mark.parametrize(("name", "value"), [("MODEL", "claude-haiku-5-5"), ("rule", lambda: "another")])
def test_another_model_or_another_rule_ends_the_verdict(conn, ready, monkeypatch, name, value) -> None:
    monkeypatch.setattr(check, name, value)
    script = store.load(conn, ready.id)
    assert {s.state for s in script.sentences} == {State.NOT_CHECKED} and script.together is None


def test_the_rule_changes_with_its_code_and_not_with_a_comment(monkeypatch) -> None:
    import inspect

    real, first = inspect.getsource, check.rule()

    def after(extra: str) -> str:
        monkeypatch.setattr(inspect, "getsource", lambda m: real(m) + extra)
        check.rule.cache_clear()
        return check.rule()

    try:
        assert after("\n# a comment\n") == first
        assert after("\nFRAGMENTS = 9\n") != first
    finally:
        monkeypatch.undo()
        check.rule.cache_clear()


def test_what_a_person_accepted_is_also_only_for_what_they_saw(conn, hill, model) -> None:
    half = yes(HIGH).model_copy(update={"verdict": "needs_context"})
    model(*draft(A), half, FINE)
    script = write.write(conn, "volcano")
    store.accept(conn, script.id, 1, 1, "fine", "test")
    assert store.load(conn, script.id).ready
    conn.execute("UPDATE pages SET corrected = corrected || ' More words.'")
    fact = store.load(conn, script.id).sentences[0].facts[0]
    assert fact.review is None and fact.state is State.NOT_CHECKED


# 2. Only what fails is corrected.


def test_only_the_sentence_that_fails_is_written_again(conn, hill, model) -> None:
    said = model(*draft(A, "Sepultó cinco pueblos."), yes(HIGH), NO, sentence(B), yes(TOWNS), FINE)
    script = write.write(conn, "volcano")
    assert [s.text for s in script.sentences] == [A, B] and [s.tries for s in script.sentences] == [0, 1]
    assert [p for p, *_ in said] == ["plan", "draft", "verify", "verify", "correct", "verify", "together"]
    assert script.ready and script.run.end is End.COMPLETE


def test_after_two_corrections_it_is_marked_and_the_run_goes_on(conn, hill, model) -> None:
    bad = "Sepultó cinco pueblos."
    said = model(*draft(bad, A), NO, sentence(bad), NO, sentence(bad), NO, yes(HIGH), FINE)
    script = write.write(conn, "volcano")
    first, second = script.sentences
    assert [p for p, *_ in said].count("correct") == 2 and first.tries == 2
    assert first.state is State.UNSUPPORTED and "2 corrections" in first.note
    assert second.state is State.SUPPORTED and script.together is not None
    assert script.run.end is End.STUCK and not script.ready
    said = model()  # going on does not start to try again
    assert write.go_on(conn, store.load(conn, script.id)).run.end is End.STUCK and said == []


def test_a_script_of_somebody_else_is_never_rewritten(conn, hill, model) -> None:
    text = "Sepultó cinco pueblos."
    said = model(Split(facts=[text], searches=[], no_fact=None), NO, FINE)
    script = write.check_script(conn, "x", [text])
    assert script.sentences[0].text == text and "correct" not in [p for p, *_ in said]
    assert script.run.end is End.COMPLETE and "Not backed: 1" in script.run.why and not script.ready


def test_approved_sentences_can_clash_together(conn, hill, model) -> None:
    clash = WholeScript(
        clashes=[TwoSentences(first=2, second=1, why="dos alturas"), TwoSentences(first=1, second=9, why="x")]
    )
    model(*draft(A, B), yes(HIGH), yes(TOWNS), clash)
    script = write.write(conn, "volcano")
    assert [(c.first, c.second) for c in script.together.clashes] == [(1, 2)]
    assert [s.text for s in script.sentences] == [A, B] and script.run.end is End.STUCK
    with pytest.raises(store.ScriptError, match="1 and 2 clash"):
        store.storyboard(conn, script)
    store.accept_together(conn, script.id, "they are different moments", "test")
    assert store.storyboard(conn, store.load(conn, script.id))


def test_without_the_last_look_it_does_not_leave(conn, ready) -> None:
    ready.together = None
    with pytest.raises(store.ScriptError, match="whole script was not checked"):
        store.storyboard(conn, ready)


# 3. The four ways to end.


@pytest.mark.parametrize(
    ("error", "end"),
    [
        (ledger.SpendLimit("it does not fit"), End.NO_BUDGET),
        (llm.NoCredit("the key has no credit"), End.NO_BUDGET),
        (llm.Unreachable("APIConnectionError"), End.ENVIRONMENT),
        (psycopg.OperationalError("the server closed"), End.ENVIRONMENT),
    ],
)
def test_a_run_that_stops_says_why_and_keeps_what_was_paid(conn, hill, model, error, end) -> None:
    model(*draft(A, B), yes(HIGH), error)
    script = write.write(conn, "volcano")
    assert script.run.end is end and not script.ready
    kept = store.load(conn, script.id)
    assert [s.state for s in kept.sentences] == [State.SUPPORTED, State.NOT_CHECKED]
    said = model(yes(TOWNS), FINE)
    done = write.go_on(conn, kept)
    assert done.ready and done.run.end is End.COMPLETE and [p for p, *_ in said] == ["verify", "together"]


def test_a_model_that_gives_no_answer_leaves_it_stuck_and_goes_on(conn, hill, model) -> None:
    model(*draft(A, B), llm.NoAnswer("refusal"), yes(TOWNS), FINE)
    script = write.write(conn, "volcano")
    assert [s.state for s in script.sentences] == [State.NOT_CHECKED, State.SUPPORTED]
    assert script.run.end is End.STUCK and "no usable answer for: 1" in script.run.why


@pytest.mark.parametrize(
    ("error", "end"),
    [
        (ledger.SpendLimit("x"), End.NO_BUDGET),
        (llm.Unreachable("x"), End.ENVIRONMENT),
        (llm.NoAnswer("x"), End.STUCK),
    ],
)
def test_a_run_that_ends_before_the_draft_says_it_too(conn, hill, model, error, end) -> None:
    model(error)
    with pytest.raises(write.NotStarted) as stopped:
        write.write(conn, "volcano")
    assert stopped.value.ended.end is end and store.every() == []


def test_a_run_that_was_closed_in_the_middle_does_not_say_that_it_ended(conn, hill, model) -> None:
    model(*draft(A, B), yes(HIGH), KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        write.write(conn, "volcano")
    script = store.load(conn, "el-volcan")
    assert script.run is None and "CUT in the middle" in report(script)
    assert script.sentences[0].state is State.SUPPORTED


def test_the_four_ends_are_said_with_other_words(conn, ready) -> None:
    said = {
        report(ready.model_copy(update={"run": ready.run.model_copy(update={"end": e})})).split("\n")[1]
        for e in End
    }
    assert len(said) == 4


def test_search_by_ids_only_gives_approved(conn, hill) -> None:
    (hit,) = search.search(conn, "volcano high", 1)
    assert [f.id for f in search.by_ids(conn, [hit.id, "other"])] == [hit.id]
    sources.end_approval(conn, "hill")
    assert search.by_ids(conn, [hit.id]) == []


def test_checking_at_once_gives_the_same_and_stops_the_same(conn, hill, model) -> None:
    conn.commit()
    model(*draft(A, A, A), yes(HIGH), yes(HIGH), yes(HIGH), FINE)
    script = write.write(conn, "volcano", workers=3)
    assert script.ready and script.run.end is End.COMPLETE
    model(*draft(A, A, A), *[ledger.SpendLimit("it does not fit")] * 3)
    script = write.write(conn, "volcano", workers=3)
    assert script.run.end is End.NO_BUDGET and not script.ready
