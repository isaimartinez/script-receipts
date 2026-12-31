"""The connection. With no DATABASE_URL, a PostgreSQL of its own starts in data/db."""

import os
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from functools import cache
from importlib.resources import files
from threading import Lock
from typing import Any

import psycopg
from psycopg.rows import DictRow, dict_row

from receipts.config import data_dir
from receipts.figures import marks

type Conn = psycopg.Connection[DictRow]
_starting = Lock()
OTHER_PROCESSOR = """The embedded PostgreSQL does not run on this processor: its pgvector needs a newer one.
Use the PostgreSQL of compose.yaml:
  docker compose up -d
  export DATABASE_URL=postgresql://receipts:receipts@localhost:5433/receipts"""


class NoDatabase(RuntimeError):
    """There is no database to use, and the message says what to do."""


@cache
def _own_server(path: str) -> Any:
    try:
        import pixeltable_pgserver as server
    except ImportError:
        raise NoDatabase('there is no database: set DATABASE_URL, or install the extra "local-db"') from None
    return server.get_server(path)  # type: ignore[attr-defined]


def url() -> str:
    if given := os.environ.get("DATABASE_URL"):
        return given
    path = data_dir() / "db"
    path.mkdir(parents=True, exist_ok=True)
    with _starting:  # two threads at once would start it twice
        return str(_own_server(str(path)).get_uri())


@contextmanager
def connect() -> Iterator[Conn]:
    """One transaction: it is saved at the end, or nothing is."""
    with psycopg.connect(url(), row_factory=dict_row) as conn:
        yield conn


def _schema() -> bytes:
    return files("receipts").joinpath("schema.sql").read_bytes()


def _log_size() -> int:
    log = data_dir() / "db/log"
    return log.stat().st_size if log.exists() else 0


def _killed_by_the_processor(since: int) -> bool:
    """Signal 4 is "illegal instruction". Only the log says it, and a moment after the connection closes."""
    if os.environ.get("DATABASE_URL"):
        return False
    for _ in range(50):
        said = (data_dir() / "db/log").read_bytes()[since:] if _log_size() else b""
        if found := re.search(rb"was terminated by signal (\d+)", said):
            return found[1] == b"4"
        time.sleep(0.1)
    return False


def _wait_until_it_is_back() -> None:
    """After a crash it starts again by itself. If it is told to stop before that, it takes a minute."""
    for _ in range(50):
        with suppress(psycopg.OperationalError), connect():
            return
        time.sleep(0.1)


def migrate() -> None:
    since = _log_size()
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(7261)")
        try:
            conn.execute(_schema())
        except psycopg.OperationalError as error:
            if _killed_by_the_processor(since):
                _wait_until_it_is_back()
                raise NoDatabase(OTHER_PROCESSOR) from error
            raise
        rows = conn.execute("SELECT id, text FROM fragments WHERE marks IS NULL").fetchall()
        with conn.cursor() as cursor:
            cursor.executemany(
                "UPDATE fragments SET marks = %s WHERE id = %s", [(marks(r["text"]), r["id"]) for r in rows]
            )
