"""The command line."""

import argparse
import json
import sys
from pathlib import Path

from receipts import config, db, search, sources, trace


def _say(source: sources.Source) -> str:
    state = f"approved on {source.approved_at:%Y-%m-%d}" if source.approved_at else "WAITS FOR APPROVAL"
    return (
        f"{source.id}\n  {source.title}. {source.authors}\n  {source.url}, read on {source.read_on}\n"
        f"  License: {source.license}\n  {source.pages} pages, {source.suspects} doubtful figures. {state}"
    )


def _add(args: argparse.Namespace) -> None:
    fields = json.loads(Path(args.sheet).read_text(encoding="utf-8"))
    with db.connect() as conn:
        print(_say(sources.propose(conn, sources.Proposal.model_validate(fields), Path(args.file))))


def _approve(args: argparse.Namespace) -> None:
    if not sys.stdin.isatty():
        raise SystemExit("a person approves a source, in a terminal")
    with db.connect() as conn:
        print(_say(sources.get(conn, args.id)))
        if input("\nType its id to approve it: ").strip() != args.id:
            raise SystemExit("not approved")
        print(_say(sources.approve(conn, args.id, "owner")))


def _list(_: argparse.Namespace) -> None:
    with db.connect() as conn:
        for ended in sources.end_changed(conn):
            print(f"The approval of {ended} ended: its file changed or is missing.", file=sys.stderr)
        print("\n\n".join(_say(s) for s in sources.every(conn)) or "There are no sources yet.")


def _remove(args: argparse.Namespace) -> None:
    with db.connect() as conn:
        sources.remove(conn, args.id)


def _page(args: argparse.Namespace) -> None:
    with db.connect() as conn:
        page = sources.page(conn, args.id, args.page)
        if args.image:
            Path(args.image).write_bytes(sources.page_image(conn, args.id, args.page))
    print(page.original if args.original else page.corrected)
    for doubt in page.suspects:
        print(f"Doubtful figure: {doubt.text}", file=sys.stderr)


def _figure(args: argparse.Namespace) -> None:
    if not sys.stdin.isatty():
        raise SystemExit("a person says what a figure is, in a terminal")
    with db.connect() as conn:
        sources.see_figure(conn, args.id, args.page, args.read_as, args.really, "owner")


def _search(args: argparse.Namespace) -> None:
    with db.connect() as conn:
        for hit in search.search(conn, args.query, args.limit):
            how = f"words {hit.words_rank or '-'}, meaning {hit.meaning_rank or '-'}"
            print(f"{hit.score:.4f}  {hit.id}  ({how})\n  {hit.text}\n")


def _serve(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run("receipts.api:app", host="127.0.0.1", port=args.port)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="receipts", description=__doc__)
    commands = root.add_subparsers(required=True, metavar="command")

    p = commands.add_parser("add", help="save a source, which then waits for approval")
    p.add_argument("sheet", help="JSON with its id, title, authors, url, read_on, language and license")
    p.add_argument("file", help="pdf, html, txt or md")
    p.set_defaults(run=_add)

    p = commands.add_parser("approve", help="approve a source. Only a person, in a terminal")
    p.add_argument("id")
    p.set_defaults(run=_approve)

    p = commands.add_parser("sources", help="list the sources")
    p.set_defaults(run=_list)

    p = commands.add_parser("remove", help="remove a source and its text")
    p.add_argument("id")
    p.set_defaults(run=_remove)

    p = commands.add_parser("page", help="read one page")
    p.add_argument("id")
    p.add_argument("page", type=int)
    p.add_argument("--original", action="store_true", help="as it was read, with no correction")
    p.add_argument("--image", help="also save how it looks, in this PNG")
    p.set_defaults(run=_page)

    p = commands.add_parser("figure", help="say what a doubtful figure really is. Only a person")
    p.add_argument("id")
    p.add_argument("page", type=int)
    p.add_argument("read_as")
    p.add_argument("really")
    p.set_defaults(run=_figure)

    p = commands.add_parser("search", help="search in the approved sources")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=8)
    p.set_defaults(run=_search)

    p = commands.add_parser("serve", help="start the API on this machine")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(run=_serve)
    return root


def main() -> None:
    config.load_env()
    args = parser().parse_args()
    if args.run is not _serve:
        trace.start()
        db.migrate()
    try:
        args.run(args)
    except (sources.SourceError, FileNotFoundError) as error:
        raise SystemExit(str(error)) from None
    finally:
        trace.stop()
