"""Writes a script from the approved sources, checks it, and corrects only what fails.

A run ends in one of four ways, and they are never said as if they were the same: it finished, there is no
budget, it is stuck, or the environment failed. What was already checked is saved after each step, so
continuing does not pay for it again.
"""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import UTC, datetime

import psycopg
from openinference.semconv.trace import SpanAttributes
from psycopg.pq import TransactionStatus
from pydantic import Field

from receipts import check, db, llm, search, sources, store, trace
from receipts.check import DATA, Split, _Shape
from receipts.db import Conn
from receipts.ledger import SpendLimit
from receipts.script import End, Fact, RunEnd, Script, Sentence, SourceNote, State
from receipts.search import Found
from receipts.text import fold

AT_ONCE = 5
LANGUAGES = {"en": "English", "es": "Mexican Spanish"}
DRAFT_FRAGMENTS = 24
MAX_TRIES = 2
FAILS = frozenset((State.UNSUPPORTED, State.CONTRADICTED))


class NotStarted(RuntimeError):
    """The run ended before there was a script to save."""

    def __init__(self, ended: RunEnd) -> None:
        super().__init__(ended.why)
        self.ended = ended


class Queries(_Shape):
    queries: list[str] = Field(description="From 3 to 6 short searches")


class DraftFact(_Shape):
    text: str = Field(description="The fact alone, in the language of the script")
    other_language: str = Field(description="The same fact, in English if it is in Spanish, or in Spanish")
    fragments: list[int] = Field(description="The numbers of the fragments that say it")


class DraftSentence(_Shape):
    text: str
    facts: list[DraftFact]
    no_fact: str | None = Field(description="If it has no facts, why: a question, a transition")


class Draft(_Shape):
    title: str
    sentences: list[DraftSentence]


PLAN = """You plan the searches for a short script. The library has documents in English and in Spanish.
Give from 3 to 6 short searches, some in each language, that together would find what the script needs."""

RULES = f"""{DATA}

- Every fact has to be said by a fragment. If the fragments do not say it, leave it out, even if you know it.
- Do not calculate, convert units, round or join figures. Write a figure as the source has it.
- If two fragments disagree about something, leave it out, or say that there are different accounts.
- If a true figure would make a listener understand something false, add what is missing or leave it out.
- For each sentence, list each of its facts alone, with its fragments. A question or a transition has none."""

WRITE = f"""You write the script of a short video, using only what the fragments say.

{RULES}
- Short sentences, said aloud by a narrator. The first one gives a reason to stay. No exaggeration."""

CORRECT = f"""One sentence of a script was checked against the sources, and it failed. Write only that sentence again.

{RULES}
- Keep what was backed. Change what failed for what the fragments do say, or leave that part out.
- The other sentences are already approved and will not change. Do not repeat or deny what they say.
- One short sentence, said aloud by a narrator, in the same language."""


def slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", fold(title)).strip("-")[:60].strip("-") or "script"


def notes(conn: Conn, script: Script) -> list[SourceNote]:
    used = {r.source for s in script.sentences for f in s.facts for r in (*f.receipts, *f.against)}
    fields = SourceNote.model_fields
    return [
        SourceNote.model_validate({k: v for k, v in s.model_dump().items() if k in fields})
        for s in sources.every(conn)
        if s.id in used
    ]


def _shown(fragments: list[Found]) -> list[dict[str, object]]:
    return [
        {"fragment": n, "source": f.source_id, "page": f.page, "text": f.text}
        for n, f in enumerate(fragments, 1)
    ]


def _from_draft(item: DraftSentence, fragments: list[Found], tries: int = 0) -> Sentence:
    """The writer already split it. Code looks at that split, and nothing is checked yet."""
    parts = check.keep_everything(
        item.text,
        Split(
            facts=[f.text for f in item.facts],
            searches=[f.other_language for f in item.facts],
            no_fact=item.no_fact,
        ),
    )
    cited = sorted({n for f in item.facts for n in f.fragments if 1 <= n <= len(fragments)})
    ids = [fragments[n - 1].id for n in cited]
    return Sentence(
        text=item.text,
        facts=[Fact(text=f, cited=ids, searches=parts.to_search(n)) for n, f in enumerate(parts.facts)],
        no_fact=parts.no_fact,
        stamp=check.split_stamp(item.text, parts.facts, parts.no_fact),
        tries=tries,
    )


def _ended(end: End, why: str) -> RunEnd:
    return RunEnd(end=end, why=why, at=datetime.now(UTC))


def _how(error: Exception) -> RunEnd:
    if isinstance(error, SpendLimit | llm.NoCredit):
        return _ended(End.NO_BUDGET, str(error))
    if isinstance(error, llm.NoAnswer):
        return _ended(End.STUCK, str(error))
    why = str(error) if isinstance(error, llm.ModelError) else f"the database failed: {type(error).__name__}"
    return _ended(End.ENVIRONMENT, why)


STOPS = (SpendLimit, llm.ModelError, psycopg.OperationalError)


def write(
    conn: Conn,
    topic: str,
    *,
    language: str = "es",
    seconds: int = 30,
    source_ids: list[str] | None = None,
    workers: int = 1,
) -> Script:
    if language not in LANGUAGES:
        raise ValueError(f"the language has to be one of: {', '.join(LANGUAGES)}")
    with trace.step("write script", "CHAIN", **{SpanAttributes.INPUT_VALUE: topic}):
        try:
            draft, fragments = _draft(conn, topic, language, seconds, source_ids)
        except STOPS as error:
            raise NotStarted(_how(error)) from error
        script = store.keep_new(
            Script(
                id=slug(draft.title),
                title=draft.title,
                language=language,
                sentences=[_from_draft(s, fragments) for s in draft.sentences],
                only=source_ids,
                correct=True,
            )
        )
        return go_on(conn, script, workers)


def _draft(
    conn: Conn, topic: str, language: str, seconds: int, source_ids: list[str] | None
) -> tuple[Draft, list[Found]]:
    plan = llm.ask("plan", Queries, PLAN, topic, effort="low", max_tokens=3000).value
    found: dict[str, Found] = {}
    lists = [search.search(conn, q, 10, source_ids) for q in [topic, *plan.queries[:6]] if q.strip()]
    for rank in range(10):  # the first of each search, then the second of each one
        for hits in lists:
            if rank < len(hits):
                found.setdefault(hits[rank].id, hits[rank])
    fragments = list(found.values())[:DRAFT_FRAGMENTS]
    if not fragments:
        raise ValueError("there is nothing about it in the approved sources")
    message = json.dumps(
        {
            "topic": topic,
            "language": LANGUAGES[language],
            "length": f"about {seconds} seconds, which are about {round(seconds * 2.4)} words",
            "fragments": _shown(fragments),
        },
        ensure_ascii=False,
    )
    draft = llm.ask("draft", Draft, WRITE, message, effort="high", max_tokens=16000).value
    if not draft.sentences:
        raise llm.NoAnswer("the draft has no sentences")
    return draft, fragments


def check_script(
    conn: Conn,
    title: str,
    sentences: list[str],
    *,
    language: str = "es",
    source_ids: list[str] | None = None,
    workers: int = 1,
) -> Script:
    """Checks a script that somebody else wrote. It does not change a word."""
    script = Script(
        id=slug(title),
        title=title,
        language=language,
        sentences=[Sentence(text=s) for s in sentences],
        only=source_ids,
    )
    return go_on(conn, store.keep_new(script), workers)


def go_on(conn: Conn, script: Script, workers: int = 1) -> Script:
    """Does only what is missing. Sentences that are approved are not checked or written again."""
    with trace.step("script", "CHAIN", **{SpanAttributes.INPUT_VALUE: script.title}) as span:
        _go_on(conn, script, workers)
        trace.put(span, {SpanAttributes.OUTPUT_VALUE: script.run.end.value if script.run else None})
    return script


def _go_on(conn: Conn, script: Script, workers: int) -> None:
    script.run = None
    store.save(script)
    try:
        if workers > 1:
            _check_at_once(script, workers)
        for at in range(len(script.sentences)):
            _finish_sentence(conn, script, at)
        if script.together is None:
            try:
                script.together = check.check_together(script)
            except llm.NoAnswer as error:
                script.run = _ended(End.STUCK, f"The whole script could not be checked: {error}")
        script.run = script.run or _result(script)
    except STOPS as error:
        script.run = _how(error)
        if conn.info.transaction_status is TransactionStatus.INERROR:
            conn.rollback()
    if not conn.closed:
        script.sources = notes(conn, script)
    store.save(script)


def _check_at_once(script: Script, workers: int) -> None:
    """The first check of each sentence does not depend on the others. Correcting does, so it goes after."""
    stopped: list[Exception] = []

    def one(at: int) -> None:
        if stopped:
            return
        try:
            with db.connect() as conn:
                _check_missing(conn, script, at)
        except llm.NoAnswer:
            pass  # the loop that comes after tries again, and says it
        except STOPS as error:
            stopped.append(error)

    with ThreadPoolExecutor(workers) as pool:
        # Each thread gets a copy of the context, so its steps stay under the same trace.
        jobs = [pool.submit(copy_context().run, one, at) for at in range(len(script.sentences))]
        for job in jobs:
            job.result()
    if stopped:
        raise stopped[0]


def _finish_sentence(conn: Conn, script: Script, at: int) -> None:
    while True:
        sentence = script.sentences[at]
        try:
            _check_missing(conn, script, at)
        except llm.NoAnswer as error:
            sentence.note = f"It could not be checked: {error}"
            store.save(script)
            return
        store.save(script)
        failed = script.sentences[at].state in FAILS
        if not (failed and script.correct):
            return
        if script.sentences[at].tries >= MAX_TRIES:
            script.sentences[at].note = f"It failed after {MAX_TRIES} corrections. It needs a person."
            return
        try:
            script.sentences[at] = _correct(conn, script, at)
        except llm.NoAnswer as error:
            script.sentences[at].tries += 1
            script.sentences[at].note = f"It could not be corrected: {error}"
        else:
            script.together = None
        store.save(script)


def _check_missing(conn: Conn, script: Script, at: int) -> None:
    sentence = script.sentences[at]
    if sentence.stamp and all(f.state is not State.NOT_CHECKED for f in sentence.facts):
        return
    with trace.step("sentence", "CHAIN", **{SpanAttributes.INPUT_VALUE: sentence.text}) as span:
        _check_sentence(conn, script, sentence, at)
        trace.put(span, {SpanAttributes.OUTPUT_VALUE: sentence.state.value})


def _check_sentence(conn: Conn, script: Script, sentence: Sentence, at: int) -> None:
    if sentence.stamp is None:
        parts = check.split(sentence.text, [s.text for s in script.sentences[:at]])
        sentence.facts = [Fact(text=f, searches=parts.to_search(n)) for n, f in enumerate(parts.facts)]
        sentence.no_fact = parts.no_fact
        sentence.stamp = check.split_stamp(sentence.text, parts.facts, parts.no_fact)
    for number, fact in enumerate(sentence.facts):
        if fact.state is State.NOT_CHECKED:
            sentence.facts[number] = check.check_fact(
                conn,
                fact.text,
                sentence=sentence.text,
                cited=fact.cited,
                searches=fact.searches,
                source_ids=script.only,
            )
            store.save(script)
    sentence.note = ""


def _correct(conn: Conn, script: Script, at: int) -> Sentence:
    """Another version of one sentence. The rest of the script goes only as something to read."""
    old = script.sentences[at]
    found: dict[str, Found] = {}
    for fact in old.facts:
        for hit in check.look(conn, fact.text, fact.cited, fact.searches, script.only):
            found.setdefault(hit.id, hit)
    fragments = list(found.values())
    message = json.dumps(
        {
            "sentence": old.text,
            "facts": [{"fact": f.text, "result": f.state.value, "why": f.why} for f in old.facts],
            "before": [s.text for s in script.sentences[:at]],
            "after": [s.text for s in script.sentences[at + 1 :]],
            "language": LANGUAGES.get(script.language, script.language),
            "fragments": _shown(fragments),
        },
        ensure_ascii=False,
    )
    new = llm.ask("correct", DraftSentence, CORRECT, message, max_tokens=8000).value
    if not new.text.strip():
        raise llm.NoAnswer("the correction is empty")
    return _from_draft(new, fragments, old.tries + 1)


def _result(script: Script) -> RunEnd:
    unknown = [n for n, s in enumerate(script.sentences, 1) if s.state is State.NOT_CHECKED]
    failed = [n for n, s in enumerate(script.sentences, 1) if s.state in FAILS]
    waits = [n for n, s in enumerate(script.sentences, 1) if any(f.waits and not f.review for f in s.facts)]
    clashes = script.together is not None and not script.together.ready

    def which(numbers: list[int]) -> str:
        return ", ".join(map(str, numbers))

    if unknown:
        return _ended(End.STUCK, f"The model gave no usable answer for: {which(unknown)}.")
    if script.correct and failed:
        return _ended(End.STUCK, f"Still not backed after {MAX_TRIES} corrections: {which(failed)}.")
    if script.correct and clashes:
        return _ended(End.STUCK, "Two approved sentences clash, and approved ones are not rewritten.")
    parts = ["Everything was checked."]
    if failed:
        parts.append(f"Not backed: {which(failed)}.")
    if waits:
        parts.append(f"A person has to look at: {which(waits)}.")
    if clashes:
        parts.append("Two sentences clash.")
    return _ended(End.COMPLETE, " ".join(parts))


def cut_sentences(words: str) -> list[str]:
    """One sentence in each line, or cut after its final mark."""
    parts = re.split(r"\n+|(?<=[.!?…])\s+(?=[¿¡\"“A-ZÁÉÍÓÚÑ])", words)
    return [p.strip() for p in parts if p.strip()]
