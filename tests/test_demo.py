import pytest

from receipts import demo, store, write
from receipts.check import Split, Verdict, WholeScript, Words


@pytest.fixture
def script(conn, add, model):
    add("hill", "It buried <b>two</b> towns.")
    yes = Verdict(
        why="", supports=[Words(fragment=1, quote="buried <b>two</b> towns")], denies=[], verdict="supported"
    )
    model(Split(facts=["Sepultó dos pueblos"], searches=[], no_fact=None), yes, WholeScript(clashes=[]))
    return write.check_script(conn, "Dos <pueblos>", ["Sepultó dos pueblos."])


def test_only_sources_that_can_be_shown(conn, script) -> None:
    with pytest.raises(store.ScriptError, match="cannot be shown: hill"):
        demo.page(conn, [script])


def test_the_words_of_a_source_cannot_be_code(conn, script) -> None:
    script.sources[0].text_public = True
    words = demo.page(conn, [script])
    assert "buried &lt;b&gt;two&lt;/b&gt; towns" in words and "Dos &lt;pueblos&gt;" in words
    assert "<b>" not in words and "<script" not in words


def test_a_script_that_is_not_backed_is_not_shown(conn, script) -> None:
    script.together = None
    with pytest.raises(store.ScriptError, match="cannot leave yet"):
        demo.page(conn, [script])
