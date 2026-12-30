from datetime import date
from pathlib import Path

import pytest
from reportlab.pdfgen.canvas import Canvas

from receipts import config, search, sources


def test_a_source_that_waits_is_not_found(conn, add) -> None:
    add("hill", "The hill is 336 meters high.", approved=False)
    assert search.search(conn, "how high is the hill") == []
    sources.approve(conn, "hill", "test")
    assert search.search(conn, "how high is the hill")[0].source_id == "hill"
    sources.end_approval(conn, "hill")
    assert search.search(conn, "how high is the hill") == []


def test_an_approval_ends_when_the_file_changes(conn, add) -> None:
    source = add("hill", "The hill is 336 meters high.")
    assert sources.end_changed(conn) == []
    kept = config.data_dir() / "sources" / f"{source.sha256}.txt"
    kept.write_text("The hill is 999 meters high.")
    assert sources.end_changed(conn) == ["hill"]
    assert sources.get(conn, "hill").approved_at is None
    with pytest.raises(sources.SourceError, match="changed"):
        sources.approve(conn, "hill", "test")


def test_the_same_file_is_not_saved_twice(conn, add) -> None:
    add("one", "The same words.")
    with pytest.raises(sources.SourceError, match="already saved"):
        add("two", "The same words.")


def test_a_pdf_keeps_its_pages(conn, tmp_path: Path) -> None:
    path = tmp_path / "a.pdf"
    canvas = Canvas(str(path))
    for words in ("The first page.", "The hill grew 30 meters."):
        canvas.drawString(72, 700, words)
        canvas.showPage()
    canvas.save()
    proposal = sources.Proposal(
        id="pdf", title="A", authors="B", url="https://example.org", read_on=date(2026, 1, 2), language="en",
        license="CC0",
    )  # fmt: skip
    assert sources.propose(conn, proposal, path).pages == 2
    sources.approve(conn, "pdf", "test")
    assert search.search(conn, "the hill grew")[0].page == 2
    assert sources.page_image(conn, "pdf", 2).startswith(b"\x89PNG")


def test_a_web_page_is_read_with_no_scripts(tmp_path: Path) -> None:
    path = tmp_path / "a.html"
    path.write_text("<title>T</title><script>var bad = 1</script><p>Nine</p><p>years</p>", encoding="utf-8")
    ((label, words),) = sources.read_pages(path)
    assert label is None and "bad" not in words and "Nine\n\nyears" in words


def test_a_file_with_no_text_is_refused(add) -> None:
    with pytest.raises(sources.SourceError, match="no text"):
        add("empty", "  \n ")


def test_a_person_says_what_a_doubtful_figure_is(conn, add) -> None:
    source = add("old", "It ended in l952 for good.")
    assert source.suspects == 1
    sources.see_figure(conn, "old", 1, "l952", "1952", "test")
    with pytest.raises(sources.SourceError, match="not one of the doubtful"):
        sources.see_figure(conn, "old", 1, "good", "bad", "test")


def test_both_copies_of_a_page_are_kept(conn, add) -> None:
    add("old", "The erup-\ntion ended.")
    page = sources.page(conn, "old", 1)
    assert page.original == "The erup-\ntion ended." and page.corrected == "The eruption ended."


def test_search_joins_words_and_meaning(conn, add) -> None:
    add("en", "The church tower still stands in the lava.\n\nThe corn was planted in February.")
    add("es", "La torre de la iglesia sigue en pie.", language="es")
    found = search.search(conn, "torre de la iglesia")
    assert found[0].source_id == "es" and found[0].words_rank == 1 and found[0].meaning_rank == 1
    assert {f.source_id for f in search.search(conn, "torre", source_ids=["en"])} <= {"en"}


@pytest.mark.model
def test_the_real_model_crosses_languages(conn, add) -> None:
    add("tower", "The church tower still stands in the middle of the lava.")
    add("corn", "The farmer was planting corn when the ground opened.")
    add("rain", "Rainfall was measured every month at the station.")
    found = search.search(conn, "Un campesino sembraba maíz cuando se abrió la tierra")
    assert found[0].source_id == "corn"


def test_a_figure_is_found_in_the_other_language_and_common_words_do_not_hide_it(conn, add) -> None:
    for n in range(12):
        add(f"noise{n}", f"El volcán Paricutín, los años y el volcán: nota {'x' * n}.", language="es")
    add("end", "The eruption was over after 9 years.")
    found = search.search(conn, "El volcán Paricutín estuvo activo nueve años")
    assert "end" in [f.source_id for f in found]


def test_the_same_query_in_the_other_language_helps(conn, add) -> None:
    add("en", "This slab looked like a seated rabbit, and so we named the vent.")
    for n in range(9):
        add(f"es{n}", f"La boca del volcán y una roca, nota {'y' * n}.", language="es")
    fact = "A la boca le pusieron así por una roca que parecía un conejo sentado"
    other = "They named the vent for a rock that looked like a seated rabbit"
    assert search.search(conn, fact)[0].source_id != "en"
    assert search.search(conn, fact, also=[other])[0].source_id == "en"


def test_many_threads_start_only_one_database(tmp_path, monkeypatch) -> None:
    import time
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    from receipts import db

    started = []

    def slow(path):
        started.append(path)
        time.sleep(0.05)
        return SimpleNamespace(get_uri=lambda: "x")

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("RECEIPTS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("pixeltable_pgserver.get_server", slow)
    db._own_server.cache_clear()
    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(lambda _: db.url(), range(8))) == {"x"}
    db._own_server.cache_clear()
    assert len(started) == 1
