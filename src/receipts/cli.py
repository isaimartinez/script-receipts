"""The command line."""

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

from receipts import config, db, demo, ledger, search, sources, store, trace, write
from receipts.llm import ModelError
from receipts.script import End, Script, report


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


EXIT = {End.COMPLETE: 0, End.NO_BUDGET: 3, End.STUCK: 4, End.ENVIRONMENT: 5}


def _done(script: Script) -> None:
    """The four ends have different codes, so another program can tell them apart too."""
    print(f"{report(script)}\n\nSaved as {script.id}")
    if script.run and script.run.end is not End.COMPLETE:
        raise SystemExit(EXIT[script.run.end])


def _write(args: argparse.Namespace) -> None:
    with db.connect() as conn:
        try:
            script = write.write(
                conn, args.topic, language=args.language, seconds=args.seconds, workers=write.AT_ONCE
            )
        except write.NotStarted as error:
            print(f"{error.ended.end.value}: {error.ended.why}. Nothing was written.", file=sys.stderr)
            raise SystemExit(EXIT[error.ended.end]) from None
    _done(script)


def _check(args: argparse.Namespace) -> None:
    sentences = write.cut_sentences(Path(args.file).read_text(encoding="utf-8"))
    with db.connect() as conn:
        script = write.check_script(
            conn, args.title, sentences, language=args.language, workers=write.AT_ONCE
        )
    _done(script)


def _continue(args: argparse.Namespace) -> None:
    with db.connect() as conn:
        script = write.go_on(conn, store.load(conn, args.id), write.AT_ONCE)
    _done(script)


def _show(args: argparse.Namespace) -> None:
    if not args.id:
        print("\n".join(store.every()))
        return
    with db.connect() as conn:
        print(report(store.load(conn, args.id)))


def _accept(args: argparse.Namespace) -> None:
    if not sys.stdin.isatty():
        raise SystemExit("a person accepts a fact, in a terminal")
    sentence, _, fact = args.what.partition(".")
    if args.what != "together" and not (sentence.isdigit() and fact.isdigit()):
        raise SystemExit("write the fact as in the report, such as 2.1, or: together")
    with db.connect() as conn:
        print(report(store.load(conn, args.id)))
        note = input(f"\nWhy is {args.what} right as it is? (empty to leave) ").strip()
        if not note:
            raise SystemExit("not accepted")
        if args.what == "together":
            store.accept_together(conn, args.id, note, "owner")
        else:
            store.accept(conn, args.id, int(sentence), int(fact), note, "owner")


def _export(args: argparse.Namespace) -> None:
    with db.connect() as conn:
        out = json.dumps(store.storyboard(conn, store.load(conn, args.id)), ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(out + "\n", encoding="utf-8")
    else:
        print(out)


def _demo(args: argparse.Namespace) -> None:
    with db.connect() as conn:
        words = demo.page(conn, [store.load(conn, i) for i in args.ids])
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(words, encoding="utf-8")
    print(out)


def _spend(_: argparse.Namespace) -> None:
    with db.connect() as conn:
        for purpose, model, calls, used in ledger.by_purpose(conn):
            print(f"{purpose:<10} {model:<18} {calls:>5} calls  {used:>9.4f} USD")
        print(f"Total {ledger.total(conn):.4f} of {config.spend_limit():.2f} USD")
        for entry, purpose, worst in ledger.with_no_answer(conn):
            print(f"  Call {entry} ({purpose}) had no answer. It counts as {worst:.4f} USD.")


def _settle(args: argparse.Namespace) -> None:
    if not sys.stdin.isatty():
        raise SystemExit("a person says what a call cost, in a terminal, after seeing it in the Console")
    ledger.correct(args.call, Decimal(args.usd))


def _eval_review(_: argparse.Namespace) -> None:
    from receipts import evaluate

    if not sys.stdin.isatty():
        raise SystemExit("a person reviews the ten sentences, in a terminal")
    chosen = evaluate.items()
    answers = {}
    for item in evaluate.to_review(chosen):
        print(f"\n{item.id} ({item.label}, {item.changed or item.hard_kind or 'no change'})\n  {item.text}")
        if item.true_text:
            print(f"  The true one: {item.true_text}")
        for e in [*item.evidence, *([item.offered_quote] if item.offered_quote else [])]:
            print(f'  {e.source}, printed p. {e.printed_page} (PDF {e.pdf_page}): "{e.quote}"')
        print(f"  {item.note}")
        answers[item.id] = input("Empty if it is right, or what is wrong: ").strip() or "ok"
    evaluate.freeze(chosen, answers, "owner")
    print("The set is frozen. If one of the fifty changes now, it has to be reviewed again.")


def _eval_run(args: argparse.Namespace) -> None:
    from receipts import evaluate

    end, why, results = evaluate.run(args.group, args.system)
    chosen = [i for i in evaluate.items() if i.group == args.group]
    print(json.dumps(evaluate.summary(args.group, args.system, results, chosen), indent=2))
    print(f"{end.value}: {why}", file=sys.stderr)
    if end is not End.COMPLETE:
        raise SystemExit(EXIT[end])


def _serve(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run("receipts.api:app", host="127.0.0.1", port=args.port)


def _mcp(_: argparse.Namespace) -> None:
    try:
        from receipts import mcp_server
    except ImportError:
        raise SystemExit('the MCP server needs the extra "mcp"') from None
    mcp_server.main()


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

    p = commands.add_parser("write", help="write a script from the approved sources, and check it")
    p.add_argument("topic")
    p.add_argument("--language", default="es", choices=sorted(write.LANGUAGES))
    p.add_argument("--seconds", type=int, default=30)
    p.set_defaults(run=_write)

    p = commands.add_parser("check", help="check a script that already exists, with no change to it")
    p.add_argument("file", help="a text, with one sentence in each line or not")
    p.add_argument("--title", required=True)
    p.add_argument("--language", default="es", choices=sorted(write.LANGUAGES))
    p.set_defaults(run=_check)

    p = commands.add_parser("continue", help="check what is missing, and correct only what fails")
    p.add_argument("id")
    p.set_defaults(run=_continue)

    p = commands.add_parser("show", help="show a script with its receipts, or list them all")
    p.add_argument("id", nargs="?")
    p.set_defaults(run=_show)

    p = commands.add_parser("accept", help="leave as it is a fact that waits. Only a person, in a terminal")
    p.add_argument("id")
    p.add_argument("what", help="as in the report, such as 2.1. Or: together")
    p.set_defaults(run=_accept)

    p = commands.add_parser("export", help="the sources and scenes for a video tool. Only if all is backed")
    p.add_argument("id")
    p.add_argument("--out")
    p.set_defaults(run=_export)

    p = commands.add_parser("demo", help="a page with finished scripts, with no server and no key")
    p.add_argument("ids", nargs="+")
    p.add_argument("--out", default="data/demo/index.html")
    p.set_defaults(run=_demo)

    p = commands.add_parser("spend", help="what the calls to the models cost")
    p.set_defaults(run=_spend)

    p = commands.add_parser("settle", help="say what a call with no answer cost. Only a person")
    p.add_argument("call", type=int)
    p.add_argument("usd")
    p.set_defaults(run=_settle)

    p = commands.add_parser("eval", help="the test with false and true sentences")
    parts = p.add_subparsers(required=True, metavar="part")
    q = parts.add_parser("review", help="review ten of the fifty, and freeze the set. Only a person")
    q.set_defaults(run=_eval_review)
    q = parts.add_parser("run", help="run a group with a system. Only tuning runs before the set is frozen")
    q.add_argument("group", choices=["tuning", "main", "hard"])
    q.add_argument("system", choices=["receipts", "receipts-haiku", "whole", "whole-haiku"])
    q.set_defaults(run=_eval_run)

    p = commands.add_parser("serve", help="start the API on this machine")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(run=_serve)

    p = commands.add_parser("mcp", help="start the MCP server, for an assistant")
    p.set_defaults(run=_mcp)
    return root


def main() -> None:
    config.load_env()
    args = parser().parse_args()
    if args.run not in (_serve, _mcp):
        trace.start()
    try:
        if args.run not in (_serve, _mcp):
            db.migrate()
        args.run(args)
    except (
        sources.SourceError,
        store.ScriptError,
        ModelError,
        ledger.SpendLimit,
        db.NoDatabase,
        FileNotFoundError,
        ValueError,
    ) as error:
        raise SystemExit(str(error)) from None
    finally:
        trace.stop()
