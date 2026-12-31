"""A check is not trusted until it has been seen failing.

Breaks one thing at a time in a copy of the code, and runs the tests that look after it. If they still pass,
they look after nothing. Usage: uv run python scripts/see-it-fail.py [words of the names to run]

With RECEIPTS_TEST_DATABASE_URL, each one gets a database of its own in that server.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg

ROOT = Path(__file__).resolve().parent.parent

# What is broken, in which file, the code, what replaces it, and the test that has to see it.
BREAKS = [
    ("lock 1: accept a quote that is not there", "check.py", "        if place is None:\n            continue\n",
     "        if place is None:\n            place = (0, len(hit.text))\n", "lock_1"),
    ("lock 2: do not compare figures", "check.py", "        if lost:\n", "        if False:\n", "lock_2"),
    ("lock 3: ignore the no of the model", "check.py",
     'verdict.verdict in ("supported", "needs_context")', "True", "lock_3"),
    ("misleading passes with nobody seeing it", "script.py", "frozenset((State.NEEDS_CONTEXT, State.CONFLICT))",
     "frozenset((State.CONFLICT,))", "misleading or what_waits"),
    ("a sentence is worth its best fact", "script.py", "return max((f.state", "return min((f.state", "worst_fact"),
    ("search in sources that wait", "search.py",
     "          WHERE s.approved_at IS NOT NULL\n            AND", "          WHERE true\n            AND", "waits_is_not_found"),
    ("a split can lose a figure", "check.py", "[sentence] if changed else facts", "facts", "split_cannot_lose"),
    ("a key goes to the traces", "trace.py", "value = value.replace(secret, HIDDEN)", "pass", "key_is_never_saved"),
    ("figures do not help the search", "search.py", '"marks": figures.marks(query)', '"marks": []',
     "common_words_do_not_hide"),
    ("the other language does not help the search", "search.py", "[query, *(a for a in also or [] if a.strip())]", "[query]",
     "other_language_helps"),
    ("the fifty run before the review", "evaluate.py", '    if group != "tuning":\n        must_be_frozen', '    if False:\n        must_be_frozen',
     "before_a_person_reviews"),
    ("a frozen set can change", "evaluate.py", '["set"] != set_version(chosen)', '["set"] is None', "frozen_set_that_changes"),
    ("a fact is judged without its sentence", "check.py", "sentence=sentence or fact", "sentence=fact", "listener_hears"),
    ("the demo shows a source that is not public", "demo.py", "if not s.text_public", "if False", "can_be_shown"),
    ("the words of a source are code in the demo", "demo.py", "escape(receipt.quote)", "receipt.quote", "cannot_be_code"),
    ("the model leaves its own traces", "llm.py", ", open_telemetry=False", "", "trace_by_itself"),
    # 1. A verdict is only for what was checked.
    ("version of the sentence", "check.py", '("the sentence", old.text != new.text)', '("the sentence", False)',
     "changing_a_sentence"),
    ("version of the source", "check.py", 'version(r["sha256"], r["words"], r["seen"])', 'version("same")',
     "changing_the_source"),
    ("version of the model", "check.py", '("the model", old.model != new.model)',
     '("the model", False)', "another_model"),
    ("version of the rule", "check.py", '("the rule", old.rule != new.rule)',
     '("the rule", False)', "another_model"),
    ("the rule does not look at the code", "check.py", "return version(*parts, ", "return version(", "rule_changes"),
    ("a state with no stamp", "check.py", "            if fact.stamp is None:\n", "            if False:\n",
     "state_written_by_hand"),
    ("a new source does not matter", "check.py", "sorted(old.sources.keys() | new.sources.keys())",
     "sorted(old.sources)", "new_source"),
    ("what a person accepted stays", "check.py",
     "State.NOT_CHECKED, why, None, None", "State.NOT_CHECKED, why, None, fact.review", "person_accepted"),
    # 2. Only what fails is corrected.
    ("write approved sentences again", "write.py", "failed = script.sentences[at].state in FAILS",
     "failed = script.sentences[at].tries == 0", "only_the_sentence"),
    ("no limit of corrections", "write.py", "MAX_TRIES = 2", "MAX_TRIES = 5", "two_corrections"),
    ("rewrite the script of somebody else", "write.py", "failed and script.correct", "failed", "somebody_else"),
    ("no last look at the whole script", "store.py", "    if script.together is None:\n        found.append",
     "    if False:\n        found.append", "last_look"),
    ("clashes do not stop it", "store.py", "    elif not script.together.ready:\n", "    elif False:\n",
     "clash_together"),
    # 3. The four ways to end.
    ("no budget said as a failure", "write.py", "SpendLimit | llm.NoCredit", "llm.NoCredit", "stops_says_why"),
    ("no credit said as a failure", "llm.py", '"credit balance" in said or "usage limit" in said', "False",
     "no_money"),
    ("the environment said as stuck", "write.py", "_ended(End.ENVIRONMENT, why)", "_ended(End.STUCK, why)",
     "stops_says_why"),
    ("stuck said as complete", "write.py", "    if script.correct and failed:\n", "    if False:\n",
     "two_corrections"),
    ("no answer said as complete", "write.py", "    if unknown:\n", "    if False:\n", "gives_no_answer"),
    ("closed in the middle said as ended", "write.py", "    script.run = None\n",
     '    script.run = _ended(End.COMPLETE, "")\n', "closed_in_the_middle_does_not"),
    ("a cut call is free", "ledger.py", "sum(coalesce(spent, reserved)), 0)", "sum(spent), 0)",
     "worst_case or closed_in_the_middle_counts"),
    ("the limit does not stop", "ledger.py", "if used + worst > limit:", "if False:", "limit or not_fit"),
    ("another processor is an error with no way out", "db.py", "            if _killed_by_the_processor(since):\n",
     "            if False:\n", "says_what_to_do"),
    ("the log is read too soon", "db.py", "range(50):\n        said", "range(1):\n        said", "a_moment_later"),
    ("any crash is blamed on the processor", "db.py", "            if _killed_by_the_processor(since):\n",
     "            if True:\n", "not_blamed"),
]  # fmt: skip


@contextmanager
def own_database() -> Iterator[dict[str, str]]:
    """They run at the same time and empty the tables, so two of them cannot share one."""
    server = os.environ.get("RECEIPTS_TEST_DATABASE_URL")
    if not server:
        yield {}
        return
    name = f"see_it_fail_{uuid4().hex}"
    with psycopg.connect(server, autocommit=True) as conn:
        conn.execute(f"CREATE DATABASE {name}")  # type: ignore[arg-type]
    try:
        yield {"RECEIPTS_TEST_DATABASE_URL": urlsplit(server)._replace(path=f"/{name}").geturl()}
    finally:
        with psycopg.connect(server, autocommit=True) as conn:
            conn.execute(f"DROP DATABASE {name} WITH (FORCE)")  # type: ignore[arg-type]


def run(name: str, file: str, old: str, new: str, tests: str) -> tuple[str, bool, str]:
    with tempfile.TemporaryDirectory() as folder, own_database() as database:
        copy = Path(folder)
        for part in ("src", "tests", "eval", "pyproject.toml"):
            source = ROOT / part
            (shutil.copytree if source.is_dir() else shutil.copy)(source, copy / part)
        path = copy / "src/receipts" / file
        code = path.read_text(encoding="utf-8")
        if code.count(old) != 1:
            return name, False, f"the code to break is {code.count(old)} times in {file}: update this script"
        path.write_text(code.replace(old, new), encoding="utf-8")
        done = subprocess.run(  # noqa: S603
            [sys.executable, "-m", "pytest", "-k", f"({tests}) and not real_model", "-x", "-p", "no:cacheprovider"],
            cwd=copy, env=os.environ | database | {"PYTHONPATH": str(copy / "src")}, capture_output=True, text=True, check=False,
        )  # fmt: skip
        lines = done.stdout.strip().splitlines() or [done.stderr[-200:]]
        failed = [line for line in lines if line.startswith("FAILED")]
        # 1 is "some test failed". Any other code is a broken run, and that proves nothing.
        # A broken run says its own error, or nobody knows why it broke.
        why = [line for line in lines if line.startswith(("E  ", "ERROR "))]
        said = failed[-1:] or [*why[:12], lines[-1]]
        return name, done.returncode == 1 and bool(failed), "\n              ".join(w[:200] for w in said)


def main() -> None:
    words = [w.lower() for w in sys.argv[1:]]
    chosen = [b for b in BREAKS if not words or any(w in b[0].lower() for w in words)]
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda b: run(*b), chosen))
    for name, seen, what in results:
        print(f"{'seen failing' if seen else 'NOT SEEN    '}  {name}\n              {what}")
    if not chosen or not all(seen for _, seen, _ in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
