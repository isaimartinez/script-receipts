"""Sources: proposed by anybody, approved only by a person."""

import hashlib
import json
import re
import shutil
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pypdfium2
from pydantic import BaseModel, Field, HttpUrl

from receipts import figures, meaning, text
from receipts.config import data_dir
from receipts.db import Conn


class SourceError(ValueError):
    """Something about a source that the person has to fix."""


class Proposal(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=60)
    title: str = Field(min_length=1)
    authors: str = Field(min_length=1)
    url: HttpUrl
    read_on: date
    language: str = Field(pattern="^(en|es)$")
    license: str = Field(min_length=1, description="As the source says it")
    license_url: HttpUrl | None = None
    text_public: bool = False
    fixes: dict[str, str] = Field(default_factory=dict)


class Source(BaseModel):
    id: str
    title: str
    authors: str
    url: str
    read_on: date
    language: str
    license: str
    license_url: str | None
    text_public: bool
    sha256: str
    approved_by: str | None
    approved_at: datetime | None
    pages: int
    suspects: int


class _Words(HTMLParser):
    BLOCKS = frozenset(("p", "div", "li", "br", "tr", "h1", "h2", "h3", "h4", "section", "article"))
    HIDDEN = frozenset(("script", "style", "noscript", "template"))

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.hidden += tag in self.HIDDEN
        if tag in self.BLOCKS:
            self.parts.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        self.hidden -= tag in self.HIDDEN and self.hidden > 0

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(re.sub(r"\s+", " ", data))


def read_pages(path: Path) -> list[tuple[str | None, str]]:
    """The printed number and the text of each page. A web page is one page with no number."""
    kind = path.suffix.lower()
    if kind == ".pdf":
        with pypdfium2.PdfDocument(path) as pdf:
            pages = []
            for index in range(len(pdf)):
                page = pdf[index]
                words = page.get_textpage().get_text_bounded().replace("\r\n", "\n")
                pages.append((pdf.get_page_label(index) or None, words))
            return pages
    raw = path.read_text(encoding="utf-8")
    if kind in (".html", ".htm"):
        parser = _Words()
        parser.feed(raw)
        raw = "".join(parser.parts)
    elif kind not in (".txt", ".md"):
        raise SourceError(f"cannot read {kind or 'a file with no extension'}: use pdf, html, txt or md")
    return [(None, raw)]


def propose(conn: Conn, proposal: Proposal, path: Path) -> Source:
    """Saves and indexes a source. It is not used in any script until a person approves it."""
    content = path.read_bytes()
    sha = hashlib.sha256(content).hexdigest()
    old = conn.execute("SELECT id FROM sources WHERE id = %s OR sha256 = %s", (proposal.id, sha)).fetchone()
    if old:
        raise SourceError(f"it is already saved as {old['id']!r}. Remove that one first")
    pages = read_pages(path)
    if not any(words.strip() for _, words in pages):
        raise SourceError("the file has no text. A scan needs its text before it is added")
    kept = data_dir() / "sources" / f"{sha}{path.suffix.lower()}"
    kept.parent.mkdir(parents=True, exist_ok=True)
    if not kept.exists():
        shutil.copyfile(path, kept)
    conn.execute(
        """INSERT INTO sources (id, title, authors, url, read_on, language, license, license_url, text_public,
                                sha256, file, fixes)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (
            proposal.id,
            proposal.title,
            proposal.authors,
            str(proposal.url),
            proposal.read_on,
            proposal.language,
            proposal.license,
            str(proposal.license_url) if proposal.license_url else None,
            proposal.text_public,
            sha,
            kept.name,
            json.dumps(proposal.fixes),
        ),
    )
    pieces: list[tuple[int, int, int, str]] = []
    for number, (label, original) in enumerate(pages, 1):
        original = original.replace("\x00", "")
        corrected = text.correct(original, proposal.fixes)
        doubts = [s.model_dump() for s in text.suspects(corrected)]
        conn.execute(
            "INSERT INTO pages VALUES (%s, %s, %s, %s, %s, %s)",
            (proposal.id, number, label, original, corrected, json.dumps(doubts)),
        )
        pieces += [(number, a, b, corrected[a:b]) for a, b in text.split(corrected)]
    vectors = meaning.of_passages([p[3] for p in pieces])
    config = {"en": "english", "es": "spanish"}[proposal.language]
    with conn.cursor() as cursor:
        cursor.executemany(
            f"""INSERT INTO fragments VALUES (%s, %s, %s, %s, %s, %s,
                to_tsvector('{config}', %s) || to_tsvector('simple', %s), %s::vector, %s)""",  # noqa: S608
            [
                (
                    f"{proposal.id}:p{page}:{a}-{b}",
                    proposal.id,
                    page,
                    a,
                    b,
                    words,
                    text.fold(words),
                    text.fold(words),
                    meaning.as_sql(vector),
                    figures.marks(words),
                )
                for (page, a, b, words), vector in zip(pieces, vectors, strict=True)
            ],
        )
    return get(conn, proposal.id)


def _check_file(row: dict[str, Any]) -> None:
    kept = data_dir() / "sources" / row["file"]
    if not kept.is_file():
        raise SourceError(f"the file of {row['id']!r} is missing")
    if hashlib.sha256(kept.read_bytes()).hexdigest() != row["sha256"]:
        raise SourceError(f"the file of {row['id']!r} changed since it was added")


def approve(conn: Conn, source_id: str, by: str) -> Source:
    row = conn.execute("SELECT * FROM sources WHERE id = %s FOR UPDATE", (source_id,)).fetchone()
    if row is None:
        raise SourceError(f"there is no source {source_id!r}")
    _check_file(row)
    conn.execute("UPDATE sources SET approved_by = %s, approved_at = now() WHERE id = %s", (by, source_id))
    return get(conn, source_id)


def end_approval(conn: Conn, source_id: str) -> Source:
    get(conn, source_id)
    conn.execute("UPDATE sources SET approved_by = NULL, approved_at = NULL WHERE id = %s", (source_id,))
    return get(conn, source_id)


def end_changed(conn: Conn) -> list[str]:
    """Ends the approval of each source whose file changed or is missing. Returns their ids."""
    ended = []
    for row in conn.execute("SELECT * FROM sources WHERE approved_at IS NOT NULL").fetchall():
        try:
            _check_file(row)
        except SourceError:
            end_approval(conn, row["id"])
            ended.append(row["id"])
    return ended


def remove(conn: Conn, source_id: str) -> None:
    get(conn, source_id)
    conn.execute("DELETE FROM sources WHERE id = %s", (source_id,))


_SELECT = """
  SELECT s.id, title, authors, url, read_on, language, license, license_url, text_public, sha256,
         approved_by, approved_at, count(p.page)::int AS pages,
         coalesce(sum(jsonb_array_length(p.suspects)), 0)::int AS suspects
  FROM sources s LEFT JOIN pages p ON p.source_id = s.id
"""


def get(conn: Conn, source_id: str) -> Source:
    row = conn.execute(_SELECT + " WHERE s.id = %s GROUP BY s.id", (source_id,)).fetchone()
    if row is None:
        raise SourceError(f"there is no source {source_id!r}")
    return Source.model_validate(row)


def every(conn: Conn) -> list[Source]:
    return [Source.model_validate(r) for r in conn.execute(_SELECT + " GROUP BY s.id ORDER BY s.id")]


class Page(BaseModel):
    source_id: str
    page: int
    label: str | None
    original: str
    corrected: str
    suspects: list[text.Suspect]


def page(conn: Conn, source_id: str, number: int) -> Page:
    row = conn.execute(
        "SELECT * FROM pages WHERE source_id = %s AND page = %s", (source_id, number)
    ).fetchone()
    if row is None:
        raise SourceError(f"{source_id!r} has no page {number}")
    return Page.model_validate(row)


def page_image(conn: Conn, source_id: str, number: int) -> bytes:
    """The page as it looks, for a person to read a figure."""
    from io import BytesIO

    row = conn.execute("SELECT file FROM sources WHERE id = %s", (source_id,)).fetchone()
    if row is None or not row["file"].endswith(".pdf"):
        raise SourceError(f"{source_id!r} has no image of its pages")
    page(conn, source_id, number)
    with pypdfium2.PdfDocument(data_dir() / "sources" / row["file"]) as pdf:
        out = BytesIO()
        pdf[number - 1].render(scale=2).to_pil().save(out, "PNG")
    return out.getvalue()


def see_figure(conn: Conn, source_id: str, number: int, read_as: str, really: str, by: str) -> None:
    """A person looked at the page and says what the figure is."""
    if read_as not in {s.text for s in page(conn, source_id, number).suspects}:
        raise SourceError(f"{read_as!r} is not one of the doubtful figures of that page")
    conn.execute(
        """INSERT INTO figures_seen (source_id, page, read_as, really, seen_by) VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (source_id, page, read_as)
           DO UPDATE SET really = excluded.really, seen_by = excluded.seen_by, seen_at = now()""",
        (source_id, number, read_as, really, by),
    )
