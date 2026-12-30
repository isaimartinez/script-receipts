"""Search by words, by meaning and by figures, only in approved sources, joined in one list."""

import json
from typing import Any

from openinference.semconv.trace import DocumentAttributes, SpanAttributes
from pydantic import BaseModel

from receipts import figures, meaning, text, trace
from receipts.db import Conn

# Reciprocal rank fusion: the position in each list counts, and not its score, which cannot be compared.
FUSION = 60
DEPTH = 40


class Found(BaseModel):
    id: str
    source_id: str
    page: int
    label: str | None
    text: str
    score: float
    words_rank: int | None
    meaning_rank: int | None
    marks_rank: int | None
    meaning_score: float | None


def search(
    conn: Conn,
    query: str,
    limit: int = 8,
    source_ids: list[str] | None = None,
    also: list[str] | None = None,
) -> list[Found]:
    """`also` is the same query in other words, such as another language. All of them make one list."""
    if not query.strip():
        raise ValueError("the search is empty")
    with trace.step("search", "RETRIEVER", **{SpanAttributes.INPUT_VALUE: query}) as span:
        best: dict[str, Found] = {}
        for words in dict.fromkeys([query, *(a for a in also or [] if a.strip())]):
            for row in _search(conn, words, source_ids):
                if row.id in best:
                    row.score += best[row.id].score
                best[row.id] = row
        rows = sorted(best.values(), key=lambda r: (-r.score, r.id))[:limit]
        for index, row in enumerate(rows):
            prefix = f"{SpanAttributes.RETRIEVAL_DOCUMENTS}.{index}"
            trace.put(
                span,
                {
                    f"{prefix}.{DocumentAttributes.DOCUMENT_ID}": row.id,
                    f"{prefix}.{DocumentAttributes.DOCUMENT_SCORE}": row.score,
                    f"{prefix}.{DocumentAttributes.DOCUMENT_CONTENT}": row.text,
                    f"{prefix}.{DocumentAttributes.DOCUMENT_METADATA}": json.dumps(
                        {
                            "words_rank": row.words_rank,
                            "meaning_rank": row.meaning_rank,
                            "marks_rank": row.marks_rank,
                            "meaning_score": row.meaning_score,
                        }
                    ),
                },
            )
        return rows


def by_ids(conn: Conn, ids: list[str]) -> list[Found]:
    """Some fragments, if their sources are still approved. In the order that was asked."""
    rows = conn.execute(
        """SELECT f.id, f.source_id, f.page, p.label, f.text, 0::float8 AS score, NULL::int AS words_rank,
                  NULL::int AS meaning_rank, NULL::int AS marks_rank, NULL::float8 AS meaning_score
           FROM fragments f JOIN sources s ON s.id = f.source_id
           JOIN pages p ON p.source_id = f.source_id AND p.page = f.page
           WHERE s.approved_at IS NOT NULL AND f.id = ANY(%s) ORDER BY array_position(%s::text[], f.id)""",
        (ids, ids),
    ).fetchall()
    return [Found.model_validate(r) for r in rows]


def _search(conn: Conn, query: str, source_ids: list[str] | None) -> list[Found]:
    values: dict[str, Any] = {
        "folded": text.fold(query),
        "vector": meaning.as_sql(meaning.of_query(query)),
        "marks": figures.marks(query),
        "sources": source_ids,
        "depth": DEPTH,
        "k": FUSION,
    }
    rows = conn.execute(
        """
        WITH allowed AS (
          SELECT f.* FROM fragments f JOIN sources s ON s.id = f.source_id
          WHERE s.approved_at IS NOT NULL
            AND (%(sources)s::text[] IS NULL OR s.id = ANY(%(sources)s::text[]))
        ), size AS (
          SELECT count(*)::float8 AS n FROM allowed
        ), asked AS (
          SELECT (quote_literal(lexeme))::tsquery AS q FROM unnest(
            to_tsvector('english', %(folded)s) || to_tsvector('spanish', %(folded)s)
            || to_tsvector('simple', %(folded)s))
        ), worth AS (
          -- A word that is everywhere, such as the name of the subject, is worth almost nothing.
          SELECT q, ln(1 + n / (SELECT count(*) FROM allowed WHERE words @@ q)) AS w FROM asked, size
          WHERE EXISTS (SELECT 1 FROM allowed WHERE words @@ q)
        ), by_words AS (
          SELECT id, row_number() OVER (ORDER BY sum(w) DESC, id) AS n
          FROM allowed JOIN worth ON words @@ q GROUP BY id ORDER BY n LIMIT %(depth)s
        ), by_marks AS (
          SELECT id, row_number() OVER (ORDER BY sum(w) DESC, meaning <=> %(vector)s::vector, id) AS n
          FROM allowed JOIN (
            SELECT m, ln(1 + n / (SELECT count(*) FROM allowed WHERE marks @> ARRAY[m])) AS w
            FROM unnest(%(marks)s::text[]) AS m, size
            WHERE EXISTS (SELECT 1 FROM allowed WHERE marks @> ARRAY[m])
          ) AS figure ON marks @> ARRAY[m]
          GROUP BY id, meaning ORDER BY n LIMIT %(depth)s
        ), by_meaning AS (
          SELECT id, 1 - (meaning <=> %(vector)s::vector) AS close,
                 row_number() OVER (ORDER BY meaning <=> %(vector)s::vector, id) AS n
          FROM allowed ORDER BY n LIMIT %(depth)s
        )
        SELECT a.id, a.source_id, a.page, p.label, a.text,
               w.n AS words_rank, m.n AS meaning_rank, g.n AS marks_rank, m.close AS meaning_score,
               (coalesce(1.0 / (%(k)s + w.n), 0) + coalesce(1.0 / (%(k)s + m.n), 0)
                + coalesce(1.0 / (%(k)s + g.n), 0))::float8 AS score
        FROM by_words w FULL JOIN by_meaning m USING (id) FULL JOIN by_marks g USING (id)
        JOIN allowed a USING (id) JOIN pages p ON p.source_id = a.source_id AND p.page = a.page
        """,
        values,
    ).fetchall()
    return [Found.model_validate(r) for r in rows]
