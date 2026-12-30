import json

import pytest
from fastapi.testclient import TestClient

from receipts.api import app

SHEET = {
    "id": "hill", "title": "The hill", "authors": "Somebody", "url": "https://example.org/hill",
    "read_on": "2026-01-02", "language": "en", "license": "CC0",
}  # fmt: skip
OWNER = {"Authorization": "Bearer a-long-test-token"}


@pytest.fixture
def client(conn, monkeypatch):
    monkeypatch.setenv("RECEIPTS_OWNER_TOKEN", "a-long-test-token")
    conn.commit()
    with TestClient(app) as c:
        yield c


def post(client, sheet=SHEET, words=b"The hill is 336 meters high.", headers=OWNER):
    files = {"file": ("../../x.txt", words)}
    return client.post("/sources", data={"proposal": json.dumps(sheet)}, files=files, headers=headers)


def test_from_a_proposal_to_a_search(client) -> None:
    assert post(client).status_code == 201
    assert client.get("/search", params={"q": "the hill"}).json() == []
    assert client.post("/sources/hill/approval", headers=OWNER).json()["approved_by"] == "owner"
    (hit,) = client.get("/search", params={"q": "the hill"}).json()
    assert hit["page"] == 1 and "336 meters" in hit["text"]


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer other"}])
def test_nobody_else_approves(client, headers) -> None:
    post(client)
    assert client.post("/sources/hill/approval", headers=headers).status_code == 401
    assert post(client, SHEET | {"id": "b"}, b"Other words.", headers).status_code == 401
    assert client.get("/sources").json()[0]["approved_at"] is None


def test_without_a_token_set_nobody_approves(client, monkeypatch) -> None:
    post(client)
    monkeypatch.delenv("RECEIPTS_OWNER_TOKEN")
    assert client.post("/sources/hill/approval", headers=OWNER).status_code == 403


def test_a_bad_sheet_says_what_is_missing(client) -> None:
    answer = post(client, {k: v for k, v in SHEET.items() if k != "license"})
    assert answer.status_code == 422 and "license" in answer.text


def test_health(client) -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_what_costs_money_asks_for_the_token(client) -> None:
    for path, body in (
        ("/scripts", {"topic": "the hill"}),
        ("/scripts/check", {"title": "x", "sentences": ["x"]}),
        ("/scripts/x/continue", None),
    ):
        assert client.post(path, json=body).status_code == 401
    assert client.get("/scripts/nothing").status_code == 409
