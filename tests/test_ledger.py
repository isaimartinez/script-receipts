from decimal import Decimal
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from receipts import ledger, llm
from receipts.check import Split
from receipts.ledger import HAIKU, OPUS, Tokens


def used(conn) -> Decimal:
    conn.commit()
    return ledger.total(conn)


def test_prices() -> None:
    assert ledger.cost(OPUS, Tokens(read=1_000_000)) == 4
    assert ledger.cost(OPUS, Tokens(write=1_000_000)) == 20
    assert ledger.cost(OPUS, Tokens(cache_read=1_000_000)) == Decimal("0.2")
    assert ledger.cost(HAIKU, Tokens(read=100_000)) == Decimal("0.01")
    assert ledger.cost(HAIKU, Tokens(read=100_001)) == Decimal("0.0500005")
    with pytest.raises(ValueError, match="not known"):
        ledger.cost("other", Tokens())


def test_a_call_that_does_not_fit_is_not_made(conn, monkeypatch) -> None:
    monkeypatch.setenv("RECEIPTS_SPEND_LIMIT_USD", "0.051")
    entry = ledger.reserve("a", OPUS, 1000, 1000)  # 0.005 + 0.02
    ledger.reserve("b", OPUS, 1000, 1000)
    with pytest.raises(ledger.SpendLimit):
        ledger.reserve("c", OPUS, 1000, 1000)
    ledger.settle(entry, OPUS, Tokens(read=100, write=10))
    ledger.reserve("c", OPUS, 1000, 1000)
    assert used(conn) == Decimal("0.0506")


class FakeStream:
    def __init__(self, reply):
        self.reply = reply

    def __enter__(self):
        if isinstance(self.reply, BaseException):
            raise self.reply
        return self

    def __exit__(self, *_):
        return False

    def get_final_message(self):
        return self.reply


def reply(stop="end_turn", value=None):
    usage = SimpleNamespace(
        input_tokens=100, output_tokens=50, cache_creation_input_tokens=None, cache_read_input_tokens=0
    )
    return SimpleNamespace(usage=usage, stop_reason=stop, parsed_output=value)


@pytest.fixture
def api(conn, monkeypatch):
    def start(answer):
        messages = SimpleNamespace(
            count_tokens=lambda **_: SimpleNamespace(input_tokens=100), stream=lambda **_: FakeStream(answer)
        )
        monkeypatch.setattr(llm, "_client", lambda: SimpleNamespace(messages=messages))

    return start


def ask():
    return llm.ask("t", Split, "system", "message", max_tokens=1000)


def test_a_good_answer_is_paid_at_its_real_cost(conn, api) -> None:
    api(reply(value=Split(facts=["a"], searches=[], no_fact=None)))
    answer = ask()
    assert answer.value.facts == ["a"] and answer.cost == used(conn) == Decimal("0.0014")


@pytest.mark.parametrize("stop", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_an_answer_that_did_not_end_is_paid_and_not_used(conn, api, stop) -> None:
    api(reply(stop, Split(facts=["a"], searches=[], no_fact=None)))
    with pytest.raises(llm.ModelError, match=stop):
        ask()
    assert used(conn) == Decimal("0.0014")


def test_a_call_that_breaks_counts_as_its_worst_case(conn, api) -> None:
    api(anthropic.APIConnectionError(request=httpx2.Request("POST", "https://example.org")))
    with pytest.raises(llm.ModelError, match="APIConnectionError"):
        ask()
    assert used(conn) == Decimal("0.0205")


def test_a_call_closed_in_the_middle_counts_as_spent_until_a_person_says(conn, api) -> None:
    api(KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        ask()
    assert used(conn) == Decimal("0.0205")
    ((entry, _, worst),) = ledger.with_no_answer(conn)
    assert worst == Decimal("0.0205")
    with pytest.raises(ValueError, match="cannot have cost"):
        ledger.correct(entry, Decimal(1))
    ledger.correct(entry, Decimal("0.003"))
    assert used(conn) == Decimal("0.003") and ledger.with_no_answer(conn) == []
    with pytest.raises(ValueError, match="not a call with no answer"):
        ledger.correct(entry, Decimal(0))


def bad_request(message):
    response = httpx2.Response(400, request=httpx2.Request("POST", "https://example.org"))
    return anthropic.BadRequestError(message, response=response, body=None)


def test_a_call_that_never_ran_costs_nothing(conn, api) -> None:
    api(bad_request("bad field"))
    with pytest.raises(llm.Unreachable):
        ask()
    assert used(conn) == 0


@pytest.mark.parametrize(
    "said", ["Your credit balance is too low", "You have reached your specified API usage limits"]
)
def test_a_key_with_no_money_is_not_a_failure_of_the_environment(conn, api, said) -> None:
    api(bad_request(said))
    with pytest.raises(llm.NoCredit):
        ask()


def test_over_the_limit_the_model_is_not_called(conn, api, monkeypatch) -> None:
    monkeypatch.setenv("RECEIPTS_SPEND_LIMIT_USD", "0.01")
    api(AssertionError("it was called"))
    with pytest.raises(ledger.SpendLimit):
        ask()
