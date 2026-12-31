"""The embedded PostgreSQL cannot run on some processors, and then it has to say what to do."""

import os
import signal
import time
from threading import Thread

import psycopg
import pytest

from receipts import cli, db


@pytest.fixture
def crash(monkeypatch, tmp_path_factory):
    """A real server, and a signal that ends it in the middle of the schema, as the processor does."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("RECEIPTS_DATA_DIR", str(tmp_path_factory.mktemp("crash")))
    monkeypatch.setattr(db, "_schema", lambda: b"SELECT pg_sleep(20)")
    where = db.url()

    def end(number):
        with psycopg.connect(where, autocommit=True) as conn:
            for _ in range(100):
                found = conn.execute(
                    "SELECT pid FROM pg_stat_activity WHERE query LIKE 'SELECT pg_sleep%'"
                ).fetchone()
                if found:
                    return os.kill(found[0], number)
                time.sleep(0.1)

    def start(number):
        Thread(target=end, args=(number,), daemon=True).start()

    yield start
    db._wait_until_it_is_back()
    began = time.monotonic()
    db._own_server(str(db.data_dir() / "db")).stop()
    assert time.monotonic() - began < 10


def test_the_log_can_say_why_a_moment_later(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("RECEIPTS_DATA_DIR", str(tmp_path))
    log = tmp_path / "db/log"
    log.parent.mkdir()
    log.write_text("LOG:  server process (PID 1) was terminated by signal 9: Killed\n")  # of another day
    since = db._log_size()

    def later():
        time.sleep(0.3)
        with log.open("a") as file:
            file.write("LOG:  server process (PID 2) was terminated by signal 4: Illegal instruction\n")

    Thread(target=later, daemon=True).start()
    assert db._killed_by_the_processor(since)


def test_another_processor_says_what_to_do(crash, monkeypatch) -> None:
    crash(signal.SIGILL)
    monkeypatch.setattr("sys.argv", ["receipts", "sources"])
    with pytest.raises(SystemExit, match="docker compose up -d"):
        cli.main()


def test_another_crash_is_not_blamed_on_the_processor(crash) -> None:
    crash(signal.SIGKILL)
    with pytest.raises(psycopg.OperationalError):
        db.migrate()
