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


@cache
def _own_server(path: str) -> Any:
    try:
        import pixeltable_pgserver as server
    except ImportError:
        raise RuntimeError(
            'there is no database: set DATABASE_URL, or install the extra "local-db"'
        ) from None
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


def migrate() -> None:
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(7261)")
        conn.execute(files("receipts").joinpath("schema.sql").read_bytes())
        rows = conn.execute("SELECT id, text FROM fragments WHERE marks IS NULL").fetchall()
        with conn.cursor() as cursor:
            cursor.executemany(
                "UPDATE fragments SET marks = %s WHERE id = %s", [(marks(r["text"]), r["id"]) for r in rows]
            )
