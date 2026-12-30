"""The embedded PostgreSQL cannot run on some processors, and then it has to say what to do."""

from contextlib import contextmanager

import psycopg
import pytest

from receipts import cli, db

LOG = "LOG:  server process (PID 2521) was terminated by signal {}\n"


@pytest.fixture
def crash(monkeypatch, tmp_path):
    """A server that closes in the middle of the first query of the schema, and what its log says."""

    class Closes:
        def execute(self, query):
            if isinstance(query, bytes):
                raise psycopg.OperationalError("server closed the connection unexpectedly")

    @contextmanager
    def connect():
        yield Closes()

    def start(signal):
        monkeypatch.delenv("DATABASE_URL", raising=False)
        monkeypatch.setenv("RECEIPTS_DATA_DIR", str(tmp_path))
        monkeypatch.setattr(db, "connect", connect)
        (tmp_path / "db").mkdir()
        (tmp_path / "db/log").write_text(LOG.format(signal), encoding="utf-8")

    return start


def test_another_processor_says_what_to_do(crash, monkeypatch) -> None:
    crash("4: Illegal instruction")
    monkeypatch.setattr("sys.argv", ["receipts", "sources"])
    with pytest.raises(SystemExit, match="docker compose up -d"):
        cli.main()


def test_another_crash_is_not_blamed_on_the_processor(crash) -> None:
    crash("9: Killed")
    with pytest.raises(psycopg.OperationalError):
        db.migrate()


def test_a_database_of_somebody_else_is_not_the_embedded_one(crash, monkeypatch) -> None:
    crash("4: Illegal instruction")
    monkeypatch.setenv("DATABASE_URL", "postgresql://elsewhere/x")
    with pytest.raises(psycopg.OperationalError):
        db.migrate()
