"""Where the scripts are kept, and how one leaves. A script leaves only if all of it is backed."""

import re
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any

from receipts import config, figures, text
from receipts.check import forget_what_changed, seen_figures
from receipts.db import Conn
from receipts.script import Fact, Receipt, Review, Script

_saving = Lock()


class ScriptError(ValueError):
    """The script does not exist, or cannot leave yet."""


def _path(script_id: str) -> Path:
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", script_id):
        raise ScriptError(f"{script_id!r} is not the id of a script")
    folder = config.data_dir() / "scripts"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{script_id}.json"


def every() -> list[str]:
    return sorted(p.stem for p in (config.data_dir() / "scripts").glob("*.json"))


def load(conn: Conn, script_id: str) -> Script:
    """With only the verdicts that are still worth something."""
    path = _path(script_id)
    if not path.exists():
        raise ScriptError(f"there is no script {script_id!r}")
    return forget_what_changed(conn, Script.load(path))


def keep_new(script: Script) -> Script:
    """Never writes over another script: the second one with the same title is "title-2"."""
    number, script_id = 1, script.id
    while _path(script_id).exists():
        number += 1
        script_id = f"{script.id}-{number}"
    script = script.model_copy(update={"id": script_id})
    save(script)
    return script


def save(script: Script) -> None:
    """Whole or not at all: a program closed in the middle does not leave half a file."""
    path = _path(script.id)
    with _saving:
        half = path.with_suffix(".part")
        script.save(half)
        half.replace(path)


def accept(conn: Conn, script_id: str, sentence: int, fact: int, note: str, person: str) -> Fact:
    """A person looked at a fact that waits, and leaves it as it is. No tool of a model can call this."""
    script = load(conn, script_id)
    try:
        if sentence < 1 or fact < 1:
            raise IndexError
        found = script.sentences[sentence - 1].facts[fact - 1]
    except IndexError:
        raise ScriptError(f"there is no fact {sentence}.{fact}") from None
    if not found.waits:
        raise ScriptError(f"{sentence}.{fact} is {found.state.value}: it does not wait for a person")
    found.review = Review(by=person, at=datetime.now(UTC), note=note)
    save(script)
    return found


def accept_together(conn: Conn, script_id: str, note: str, person: str) -> None:
    """A person heard the clashes of the whole script, and they are fine."""
    script = load(conn, script_id)
    if script.together is None or not script.together.clashes:
        raise ScriptError("the whole script has nothing that waits for a person")
    script.together.review = Review(by=person, at=datetime.now(UTC), note=note)
    save(script)


def _still_true(conn: Conn, receipt: Receipt, sha256: dict[str, str]) -> str | None:
    row = conn.execute(
        """SELECT p.corrected, s.sha256, s.approved_at FROM pages p JOIN sources s ON s.id = p.source_id
           WHERE s.id = %s AND p.page = %s""",
        (receipt.source, receipt.page),
    ).fetchone()
    where = f"{receipt.source}, p. {receipt.page}"
    if row is None or row["approved_at"] is None:
        return f"{where}: the source is not approved now"
    if sha256.get(receipt.source) != row["sha256"]:
        return f"{where}: the source changed"
    if text.find_quote(receipt.quote, row["corrected"]) is None:
        return f"{where}: the quote is not there"
    return None


def problems(conn: Conn, script: Script) -> list[str]:
    """Why it cannot leave. It looks at the library again, so a file changed by hand does not pass."""
    found = []
    sha256 = {s.id: s.sha256 for s in script.sources}
    for number, sentence in enumerate(script.sentences, 1):
        if not sentence.facts:
            if sentence.no_fact is None:
                found.append(f"{number} not_checked: {sentence.note or 'nobody checked it'}")
            elif figures.has_data(sentence.text):
                found.append(f"{number}: it has a figure, a date or a name, so it is a fact")
        for at, fact in enumerate(sentence.facts, 1):
            if not fact.ready:
                waits = "it waits for a person" if fact.waits else fact.why
                found.append(f"{number}.{at} {fact.state.value}: {waits}")
                continue
            if not fact.receipts:
                found.append(f"{number}.{at}: it has no receipts")
            found += [f"{number}.{at} {p}" for r in fact.receipts if (p := _still_true(conn, r, sha256))]
            quotes = [text.as_seen(r.quote, seen_figures(conn, r.source, r.page)) for r in fact.receipts]
            lost = figures.missing(fact.text, quotes)
            if lost and fact.review is None:
                found.append(f"{number}.{at}: the quotes do not have {', '.join(lost)}")
    if script.together is None:
        found.append("the whole script was not checked")
    elif not script.together.ready:
        found += [f"{c.first} and {c.second} clash: {c.why}" for c in script.together.clashes]
    return found


def storyboard(conn: Conn, script: Script) -> dict[str, Any]:
    """The sources and the scenes for a video tool. Its shape is in docs/script-format.md."""
    wrong = problems(conn, script)
    if wrong:
        raise ScriptError("the script cannot leave yet:\n- " + "\n- ".join(wrong))
    scenes: list[dict[str, Any]] = []
    for number, sentence in enumerate(script.sentences, 1):
        ids = sorted({r.source for f in sentence.facts for r in f.receipts})
        backing: dict[str, Any] = {"sources": ids} if ids else {"noFact": sentence.no_fact}
        scenes.append(
            {
                "id": f"s{number}",
                "narration": {"text": sentence.text},
                "facts": [{"text": sentence.text} | backing],
            }
        )
    used = {i for s in scenes for f in s["facts"] for i in f.get("sources", [])}
    return {
        "title": script.title,
        "language": script.language,
        "sources": [
            {"id": s.id, "title": s.title, "url": s.url, "readOn": s.read_on.isoformat()}
            for s in script.sources
            if s.id in used
        ],
        "scenes": scenes,
    }
