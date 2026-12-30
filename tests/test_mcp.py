import asyncio
from typing import Any

import pytest
from mcp import Client

from receipts import config, db, sources
from receipts.check import Split, Verdict, WholeScript, Words
from receipts.mcp_server import server


def call(name: str, **values: Any) -> tuple[bool, Any]:
    async def go() -> tuple[bool, Any]:
        async with Client(server) as client:
            done = await client.call_tool(name, values)
            structured = done.structured_content
            if done.is_error:
                return False, done.content[0].text
            return True, structured.get("result", structured) if structured else done.content[0].text

    return asyncio.run(go())


def test_no_tool_does_what_is_of_a_person() -> None:
    async def names() -> set[str]:
        async with Client(server) as client:
            return {t.name for t in (await client.list_tools()).tools}

    assert asyncio.run(names()) == {
        "list_sources", "propose_source", "search", "write_script", "check_script", "continue_script",
        "show_script", "export_script", "spend",
    }  # fmt: skip


SHEET = {
    "id": "hill", "title": "The hill", "authors": "Somebody", "url": "https://example.org/hill",
    "read_on": "2026-01-02", "language": "en", "license": "CC0",
}  # fmt: skip


def test_a_proposal_waits_for_a_person(conn) -> None:
    conn.commit()
    inbox = config.data_dir() / "inbox"
    inbox.mkdir(parents=True)
    (inbox / "hill.txt").write_text("The hill is 336 meters high.")
    ok, said = call("propose_source", sheet=SHEET, file_name="hill.txt")
    assert ok and "receipts approve hill" in said
    assert call("search", query="hill") == (True, [])
    assert call("list_sources")[1][0]["approved"] is False


def test_a_proposal_only_takes_files_from_the_inbox(conn, tmp_path) -> None:
    conn.commit()
    inbox = config.data_dir() / "inbox"
    inbox.mkdir(parents=True)
    secret = tmp_path / "secret.txt"
    secret.write_text("a secret")
    (inbox / "link.txt").symlink_to(secret)
    for name in ("../../secret.txt", str(secret), "link.txt", "nothing.txt", ""):
        ok, said = call("propose_source", sheet=SHEET, file_name=name)
        assert not ok and "a secret" not in said
    assert sources.every(conn) == []


def test_from_a_script_to_its_export(conn, add, model) -> None:
    add("hill", "It buried two towns.")
    conn.commit()
    yes = Verdict(
        why="", supports=[Words(fragment=1, quote="It buried two towns")], denies=[], verdict="supported"
    )
    no = yes.model_copy(update={"verdict": "not_stated"})
    parts = Split(facts=["Sepultó dos pueblos"], searches=[], no_fact=None)
    model(parts, yes, WholeScript(clashes=[]), parts, no, WholeScript(clashes=[]))
    ok, good = call("check_script", title="Uno", sentences=["Sepultó dos pueblos."])
    assert ok and good["ready"] and good["run"] == "complete"
    ok, out = call("export_script", script_id=good["id"])
    assert ok and out["scenes"][0]["facts"] == [{"text": "Sepultó dos pueblos.", "sources": ["hill"]}]
    _, bad = call("check_script", title="Dos", sentences=["Sepultó dos pueblos."])
    ok, said = call("export_script", script_id=bad["id"])
    assert not bad["ready"] and not ok and "unsupported" in said


@pytest.mark.parametrize("script_id", ["../x", "nothing"])
def test_a_script_that_is_not_there(conn, script_id) -> None:
    conn.commit()
    ok, said = call("show_script", script_id=script_id)
    assert not ok and script_id in said


def test_the_database_is_the_one_of_the_test(conn) -> None:
    with db.connect() as other:
        assert sources.every(other) == []
