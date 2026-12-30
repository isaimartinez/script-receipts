"""The connection. With no DATABASE_URL, a PostgreSQL of its own starts in data/db."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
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


def _killed_by_the_processor() -> bool:
    """Signal 4 is "illegal instruction". Only the log of the embedded server says it."""
    log = data_dir() / "db/log"
    return (
        not os.environ.get("DATABASE_URL")
        and log.exists()
        and "terminated by signal 4" in log.read_text(encoding="utf-8", errors="replace")
    )


def migrate() -> None:
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(7261)")
        try:
            conn.execute(files("receipts").joinpath("schema.sql").read_bytes())
        except psycopg.OperationalError as error:
            if _killed_by_the_processor():
                raise NoDatabase(OTHER_PROCESSOR) from error
            raise
        rows = conn.execute("SELECT id, text FROM fragments WHERE marks IS NULL").fetchall()
        with conn.cursor() as cursor:
            cursor.executemany(
                "UPDATE fragments SET marks = %s WHERE id = %s", [(marks(r["text"]), r["id"]) for r in rows]
            )
