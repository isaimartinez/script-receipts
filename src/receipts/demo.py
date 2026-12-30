"""A page with finished scripts and their receipts. It has no server, no key and no JavaScript."""

from html import escape

from receipts import store
from receipts.db import Conn
from receipts.script import Receipt, Script, SourceNote

STYLE = """
:root{--paper:#f6f4ee;--ink:#1d2421;--soft:#5d6761;--line:#cfd2c8;--mark:#1f6f54;--slip:#fffefa}
@media(prefers-color-scheme:dark){:root{--paper:#151a18;--ink:#e9ece6;--soft:#a0aba4;--line:#36403b;--mark:#7fd0ae;--slip:#1d2421}}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:18px/1.55 Georgia,'Times New Roman',serif}
main{max-width:46rem;margin:auto;padding:3rem 1.25rem 5rem}h1{font-size:2.1rem;line-height:1.15;margin:0 0 .6rem;text-wrap:balance}
h2{font-size:1.45rem;line-height:1.25;margin:3.5rem 0 1rem;text-wrap:balance}p.how{color:var(--soft);margin:0}
details{border-top:1px solid var(--line)}details:last-of-type{border-bottom:1px solid var(--line)}
summary{cursor:pointer;padding:.85rem 0;list-style:none;display:flex;gap:1rem;justify-content:space-between}
summary::-webkit-details-marker{display:none}summary:hover{color:var(--mark)}summary:focus-visible{outline:2px solid var(--mark);outline-offset:3px}
.n{font:13px/1.9 ui-monospace,Menlo,monospace;color:var(--mark);white-space:nowrap}
.slip{background:var(--slip);border:1px solid var(--line);padding:.9rem 1rem;margin:0 0 1rem}
.slip+.slip{margin-top:-.4rem}.fact{margin:0 0 .5rem;font-size:1rem}blockquote{margin:.5rem 0 0;padding:0;font-size:1rem;color:var(--soft)}
cite{display:block;font:13px/1.6 ui-monospace,Menlo,monospace;overflow-wrap:anywhere}a{color:var(--mark)}
footer{margin-top:3rem;font-size:.95rem;color:var(--soft)}
"""


def page(conn: Conn, scripts: list[Script]) -> str:
    """Only scripts that can leave, and only sources whose text can be shown in public."""
    for script in scripts:
        if wrong := store.problems(conn, script):
            raise store.ScriptError(f"{script.id} cannot leave yet:\n- " + "\n- ".join(wrong))
        if private := [s.id for s in script.sources if not s.text_public]:
            raise store.ScriptError(f"{script.id} quotes sources that cannot be shown: {', '.join(private)}")
    sources = {s.id: s for script in scripts for s in script.sources}
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Script Receipts</title><style>{STYLE}</style><main><h1>Script Receipts</h1>"
        '<p class="how">Open a sentence to see each of its facts, the exact words that back it, and their page.</p>'
        + "".join(_script(s, sources) for s in scripts)
        + "<footer><p>Sources</p>"
        + "".join(
            f'<p>{escape(s.authors)}. <a href="{escape(s.url)}">{escape(s.title)}</a>. {escape(s.license)}.</p>'
            for s in sources.values()
        )
        + "</footer></main></html>\n"
    )


def _script(script: Script, sources: dict[str, SourceNote]) -> str:
    lines = []
    for sentence in script.sentences:
        count = sum(len(f.receipts) for f in sentence.facts)
        slips = (
            "".join(
                f'<div class="slip"><p class="fact">{escape(fact.text)}</p>'
                + "".join(_receipt(r, sources[r.source]) for r in fact.receipts)
                + "</div>"
                for fact in sentence.facts
            )
            or f'<div class="slip">No fact: {escape(sentence.no_fact or "")}</div>'
        )
        label = f"{count} receipt{'s' if count != 1 else ''}"
        lines.append(
            f'<details><summary><span>{escape(sentence.text)}</span><span class="n">{label}</span></summary>'
            f"{slips}</details>"
        )
    return (
        f'<section lang="{escape(script.language)}"><h2>{escape(script.title)}</h2>{"".join(lines)}</section>'
    )


def _receipt(receipt: Receipt, source: SourceNote) -> str:
    link = f"{source.url}#page={receipt.page}" if source.url.endswith(".pdf") else source.url
    where = f"{receipt.source}, PDF page {receipt.page}"
    return (
        f'<blockquote lang="en">“{escape(receipt.quote)}”<cite><a href="{escape(link)}">{escape(where)}</a></cite>'
        "</blockquote>"
    )
