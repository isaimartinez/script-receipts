"""Only money. Before each call its worst case is reserved, and if it does not fit there is no call."""

import json
from dataclasses import dataclass
from decimal import Decimal

from receipts import db
from receipts.config import spend_limit

MILLION = Decimal(1_000_000)


class SpendLimit(RuntimeError):
    """The next call does not fit in the limit."""


@dataclass(frozen=True)
class Price:
    """USD for each million tokens."""

    read: Decimal
    write: Decimal
    cache_write: Decimal
    cache_read: Decimal


# Read on 2026-12-30. Haiku has another price for a prompt over 100,000 tokens.
OPUS = "claude-opus-5-6"
HAIKU = "claude-haiku-5-5"
_PRICES = {
    OPUS: Price(Decimal(4), Decimal(20), Decimal(5), Decimal("0.20")),
    HAIKU: Price(Decimal("0.10"), Decimal("0.50"), Decimal("0.125"), Decimal("0.01")),
}
_HAIKU_LONG = Price(Decimal("0.50"), Decimal("2.50"), Decimal("0.625"), Decimal("0.05"))


def price(model: str, prompt_tokens: int) -> Price:
    if model not in _PRICES:
        raise ValueError(f"the price of {model!r} is not known, so it cannot be used")
    return _HAIKU_LONG if model == HAIKU and prompt_tokens > 100_000 else _PRICES[model]


@dataclass(frozen=True)
class Tokens:
    read: int = 0
    write: int = 0
    cache_write: int = 0
    cache_read: int = 0

    @property
    def prompt(self) -> int:
        return self.read + self.cache_write + self.cache_read


def cost(model: str, tokens: Tokens) -> Decimal:
    p = price(model, tokens.prompt)
    total = (
        tokens.read * p.read
        + tokens.write * p.write
        + tokens.cache_write * p.cache_write
        + tokens.cache_read * p.cache_read
    )
    return total / MILLION


def reserve(purpose: str, model: str, prompt_tokens: int, max_tokens: int) -> int:
    """The worst case: all of the prompt is written to the cache, and the answer is as long as it can be."""
    worst = cost(model, Tokens(cache_write=prompt_tokens, write=max_tokens))
    limit = Decimal(str(spend_limit()))
    with db.connect() as conn:  # its own transaction, so another call sees it at once
        conn.execute("SELECT pg_advisory_xact_lock(7262)")
        used = total(conn)
        if used + worst > limit:
            raise SpendLimit(
                f"this call can cost {worst:.4f} USD, and {used:.4f} of {limit:.2f} are used or reserved"
            )
        row = conn.execute(
            "INSERT INTO ledger (purpose, model, reserved) VALUES (%s, %s, %s) RETURNING id",
            (purpose, model, worst),
        ).fetchone()
    assert row is not None  # noqa: S101 - RETURNING always gives the row
    return int(row["id"])


def settle(entry: int, model: str, tokens: Tokens) -> Decimal:
    real = cost(model, tokens)
    with db.connect() as conn:
        conn.execute(
            "UPDATE ledger SET spent = %s, tokens = %s WHERE id = %s",
            (real, json.dumps(tokens.__dict__), entry),
        )
    return real


def correct(entry: int, real: Decimal) -> None:
    """A person saw in the Console what a call with no answer really cost."""
    with db.connect() as conn:
        done = conn.execute(
            "UPDATE ledger SET spent = %s WHERE id = %s AND spent IS NULL AND reserved >= %s RETURNING id",
            (real, entry, real),
        ).fetchone()
    if done is None:
        raise ValueError(f"{entry} is not a call with no answer, or it cannot have cost that")


def with_no_answer(conn: db.Conn) -> list[tuple[int, str, Decimal]]:
    """Calls that were cut. They count as spent at their worst case until a person says what they cost."""
    rows = conn.execute("SELECT id, purpose, reserved FROM ledger WHERE spent IS NULL ORDER BY id")
    return [(r["id"], r["purpose"], Decimal(r["reserved"])) for r in rows]


def total(conn: db.Conn) -> Decimal:
    """What was spent, and for a call with no answer yet, or that broke, its worst case."""
    row = conn.execute("SELECT coalesce(sum(coalesce(spent, reserved)), 0) AS used FROM ledger").fetchone()
    assert row is not None  # noqa: S101 - a sum always gives a row
    return Decimal(row["used"])


def by_purpose(conn: db.Conn) -> list[tuple[str, str, int, Decimal]]:
    rows = conn.execute(
        """SELECT purpose, model, count(*)::int AS calls, sum(coalesce(spent, reserved)) AS used
           FROM ledger GROUP BY purpose, model ORDER BY purpose, model"""
    )
    return [(r["purpose"], r["model"], r["calls"], Decimal(r["used"])) for r in rows]
