"""Everything here runs on a database of its own, with no key and no real source."""

import hashlib
import os
from collections.abc import Iterator, Sequence
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from receipts import db, llm, meaning, sources, text
from receipts.ledger import Tokens
from receipts.llm import Answer

os.environ.pop("ANTHROPIC_API_KEY", None)


def fake_vectors(texts: Sequence[str]) -> np.ndarray:
    """Close when two texts share words. The real model has its own test."""
    out = np.zeros((len(texts), 384), dtype=np.float32)
    for row, value in enumerate(texts):
        for word in text.fold(value).split():
            out[row, int(hashlib.sha256(word.encode()).hexdigest(), 16) % 384] += 1
        out[row] /= np.linalg.norm(out[row]) or 1
    return out


@pytest.fixture(autouse=True)
def _fake_meaning(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if "model" not in request.keywords:
        monkeypatch.setattr(meaning, "of_passages", fake_vectors)
        monkeypatch.setattr(meaning, "of_query", lambda t: fake_vectors([t])[0])


@pytest.fixture(scope="session")
def _database(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    if not os.environ.get("RECEIPTS_TEST_DATABASE_URL"):
        os.environ.pop("DATABASE_URL", None)
        os.environ["RECEIPTS_DATA_DIR"] = str(tmp_path_factory.mktemp("data"))
    else:
        os.environ["DATABASE_URL"] = os.environ["RECEIPTS_TEST_DATABASE_URL"]
    db.migrate()
    yield


@pytest.fixture
def conn(_database: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[db.Conn]:
    os.environ["DATABASE_URL"] = db.url()  # before the folder changes
    monkeypatch.setenv("RECEIPTS_DATA_DIR", str(tmp_path / "data"))
    with db.connect() as c:
        c.execute("TRUNCATE sources, ledger CASCADE")
    with db.connect() as c:
        yield c


@pytest.fixture
def add(conn: db.Conn, tmp_path: Path):  # type: ignore[no-untyped-def]
    """Saves a text as a source. `approved=False` leaves it waiting."""

    def _add(source_id: str, words: str, *, language: str = "en", approved: bool = True) -> sources.Source:
        path = tmp_path / f"{source_id}.txt"
        path.write_text(words, encoding="utf-8")
        proposal = sources.Proposal(
            id=source_id,
            title=f"About {source_id}",
            authors="Somebody",
            url="https://example.org/a",
            read_on=date(2026, 1, 2),
            language=language,
            license="CC0",
        )
        source = sources.propose(conn, proposal, path)
        return sources.approve(conn, source_id, "test") if approved else source

    return _add


@pytest.fixture
def model(monkeypatch):
    """Answers in order, by the shape that is asked for, or raises the error that is in its place."""

    def start(*answers):
        said = []
        left = list(answers)

        def ask(purpose, shape, system, message, **_):
            said.append((purpose, system, message))
            answer = next(a for a in left if isinstance(a, shape | BaseException))
            left.remove(answer)
            if isinstance(answer, BaseException):
                raise answer
            return Answer(answer, 0, Tokens())

        monkeypatch.setattr(llm, "ask", ask)
        return said

    return start
