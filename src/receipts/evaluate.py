"""The test of phase 3: false and true sentences, against putting both sources whole in the prompt.

Two errors and never one average: false sentences that pass, and true ones that are rejected. Nothing but the
ten sentences for tuning can run before a person reviews ten of the fifty and freezes the set.
"""

import hashlib
import json
import random
import threading
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from math import comb
from pathlib import Path
from typing import Any, Literal

import psycopg
from pydantic import BaseModel, ConfigDict

from receipts import check, config, db, figures, ledger, llm, text, trace
from receipts.ledger import HAIKU, OPUS
from receipts.script import End, Fact, State

FOLDER = Path("eval")
SOURCES = ["usgs-b965d", "usgs-b965a"]
REVIEW_SEED, REVIEWED = 20261230, 10
WAITS = "waits"  # a person decides: it did not pass, and it was not rejected

type Group = Literal["main", "hard", "tuning"]


class _Set(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Evidence(_Set):
    source: str
    pdf_page: int
    printed_page: int | None
    quote: str
    ocr_quote: str
    ocr_ok: bool


class Item(_Set):
    id: str
    group: Group
    label: Literal["true", "false"]
    changed: Literal["date", "figure", "name"] | None
    hard_kind: Literal["not_in_source", "quote_does_not_back"] | None
    text: str
    true_text: str | None
    evidence: list[Evidence]
    offered_quote: Evidence | None
    note: str


class Result(_Set):
    item: str
    system: str
    set_version: str
    rule: str
    passed: bool
    outcome: str
    why: str
    cause: str | None = None
    lost_by_scan: bool = False
    usd: float
    seconds: float


class NotFrozen(ValueError):
    """The main set cannot run yet."""


# --- the set ---------------------------------------------------------------------------------------------


def items(folder: Path = FOLDER) -> list[Item]:
    data = json.loads((folder / "set.json").read_text(encoding="utf-8"))
    return [Item.model_validate(i) for i in data["items"]]


def set_version(chosen: Iterable[Item]) -> str:
    """Of the fifty that count. The ones for tuning can change at any time."""
    kept = [i.model_dump() for i in chosen if i.group != "tuning"]
    return hashlib.sha256(json.dumps(kept, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def to_review(chosen: list[Item]) -> list[Item]:
    fifty = sorted((i for i in chosen if i.group != "tuning"), key=lambda i: i.id)
    return sorted(random.Random(REVIEW_SEED).sample(fifty, REVIEWED), key=lambda i: i.id)  # noqa: S311


def freeze(chosen: list[Item], answers: dict[str, str], person: str, folder: Path = FOLDER) -> None:
    """`answers` has "ok" or what is wrong, for each of the ten. Only the command line calls this."""
    asked = [i.id for i in to_review(chosen)]
    if missing := [i for i in asked if i not in answers]:
        raise NotFrozen(f"not reviewed yet: {', '.join(missing)}")
    if wrong := [f"{i}: {answers[i]}" for i in asked if answers[i] != "ok"]:
        raise NotFrozen("fix these, and look at the others for the same mistake:\n- " + "\n- ".join(wrong))
    sheet = {
        "set": set_version(chosen),
        "seed": REVIEW_SEED,
        "reviewed": asked,
        "by": person,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    (folder / "frozen.json").write_text(json.dumps(sheet, indent=2) + "\n", encoding="utf-8")


def must_be_frozen(chosen: list[Item], folder: Path = FOLDER) -> None:
    path = folder / "frozen.json"
    if not path.exists():
        raise NotFrozen("a person has to review ten sentences first: receipts eval review")
    if json.loads(path.read_text(encoding="utf-8"))["set"] != set_version(chosen):
        raise NotFrozen("the set changed after it was frozen, so it has to be reviewed again")


# --- the systems -----------------------------------------------------------------------------------------


def _outcome(facts: list[Fact], no_fact: bool) -> str:
    if no_fact:
        return State.NO_FACT.value
    worst = max(facts, key=lambda f: list(State).index(f.state))
    return WAITS if any(f.waits for f in facts) and worst.state.value in _CAN_WAIT else worst.state.value


_CAN_WAIT = (State.SUPPORTED.value, State.NEEDS_CONTEXT.value, State.CONFLICT.value)


def _with_receipts(model: str) -> Callable[[db.Conn, Item], tuple[str, str]]:
    def system(conn: db.Conn, item: Item) -> tuple[str, str]:
        done = check.check_sentence(conn, item.text, model=model, source_ids=SOURCES)
        return _outcome(done.facts, not done.facts), " ".join(f.why for f in done.facts)

    return system


def _whole(model: str) -> Callable[[db.Conn, Item], tuple[str, str]]:
    """Both sources in the prompt, with the same instructions. The verdict of the model is taken as it is."""

    def system(conn: db.Conn, item: Item) -> tuple[str, str]:
        message = json.dumps({"fact": item.text}, ensure_ascii=False)
        verdict = llm.ask(
            "whole", check.Verdict, check.VERIFY, message, model=model, shared=_all_pages(conn)
        ).value
        outcome = {"not_stated": State.UNSUPPORTED.value, "needs_context": WAITS}
        return outcome.get(verdict.verdict, verdict.verdict), verdict.why

    return system


def _all_pages(conn: db.Conn) -> str:
    rows = conn.execute(
        """SELECT p.source_id, p.page, p.corrected FROM pages p JOIN sources s ON s.id = p.source_id
           WHERE s.approved_at IS NOT NULL AND s.id = ANY(%s) ORDER BY p.source_id, p.page""",
        (SOURCES,),
    ).fetchall()
    pages = [
        {"fragment": n, "source": r["source_id"], "page": r["page"], "text": r["corrected"]}
        for n, r in enumerate(rows, 1)
    ]
    return json.dumps({"fragments": pages}, ensure_ascii=False)


SYSTEMS: dict[str, Callable[[db.Conn, Item], tuple[str, str]]] = {
    "receipts": _with_receipts(OPUS),
    "receipts-haiku": _with_receipts(HAIKU),
    "whole": _whole(OPUS),
    "whole-haiku": _whole(HAIKU),
}


# --- why it failed, from the traces ----------------------------------------------------------------------


def _is_in(evidence: Evidence, words: str) -> bool:
    """A quote can be cut between two fragments, so its start or its end is enough."""
    for quote in (evidence.ocr_quote, evidence.quote):
        for part in (quote[:45], quote[-45:]):
            if text.find_quote(part, words) is not None:
                return True
    return False


def cause(item: Item, spans: list[dict[str, Any]]) -> str:
    """not_found: the search did not bring it. not_used: it did, and the model did not quote it.
    misread: it was quoted, and the verdict was still wrong. refused_by_code: the model backed a true
    sentence and a lock said no, such as when the source lists four names and never says "four"."""
    if not item.evidence:
        return "nothing_to_find"
    documents: list[str] = []
    quotes: list[str] = []
    verdicts: list[str] = []
    for span in spans:
        for name, value in span["attributes"].items():
            if name.startswith("retrieval.documents.") and name.endswith(".document.content"):
                documents.append(value)
        if span["name"] == "verify" and (said := span["attributes"].get("output.value")):
            verdict = json.loads(said)
            verdicts.append(verdict["verdict"])
            quotes += [w["quote"] for w in verdict["supports"] + verdict["denies"]]
    if item.label == "true" and verdicts and all(v == "supported" for v in verdicts):
        return "refused_by_code"
    if not all(any(_is_in(e, d) for d in documents) for e in item.evidence):
        return "not_found"
    pages = [f"{e.quote} {e.ocr_quote}" for e in item.evidence]
    if not any(text.find_quote(q, p) or text.find_quote(p[:45], q) for q in quotes for p in pages):
        return "not_used"
    return "misread"


def lost_by_scan(item: Item) -> bool:
    """The page has the figures of the sentence, and what the scan read does not."""
    clean = figures.missing(item.text, [e.quote for e in item.evidence])
    read = figures.missing(item.text, [e.ocr_quote for e in item.evidence])
    return bool(set(read) - set(clean))


# --- the run ---------------------------------------------------------------------------------------------


def run(
    group: Group, system: str, *, folder: Path = FOLDER, out: Path | None = None, workers: int = 4
) -> tuple[End, str, list[Result]]:
    """Each result is saved when it arrives, so continuing does not pay for it again."""
    everything = items(folder)
    if group != "tuning":
        must_be_frozen(everything, folder)
    chosen = [i for i in everything if i.group == group]
    out = out or config.data_dir() / "runs"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{group}-{system}.jsonl"
    version, rule = set_version(everything) if group != "tuning" else _tuning_version(chosen), check.rule()
    done = {
        r.item: r
        for r in (
            Result.model_validate_json(x) for x in (path.read_text().splitlines() if path.exists() else [])
        )
        if (r.set_version, r.rule) == (version, rule)
    }
    left = [i for i in chosen if i.id not in done]
    stop, writing = threading.Event(), threading.Lock()
    ended: list[tuple[End, str]] = []

    def one(item: Item) -> None:
        if stop.is_set():
            return
        try:
            result = _one(item, system, version, rule, out)
        except (ledger.SpendLimit, llm.NoCredit) as error:
            ended.append((End.NO_BUDGET, str(error)))
            stop.set()
        except (llm.Unreachable, psycopg.OperationalError) as error:
            ended.append((End.ENVIRONMENT, str(error)))
            stop.set()
        except llm.NoAnswer as error:
            ended.append((End.STUCK, f"{item.id}: {error}"))
        else:
            with writing:
                done[item.id] = result
                with path.open("a", encoding="utf-8") as file:
                    file.write(result.model_dump_json() + "\n")

    if left:
        one(left[0])  # alone, so a long prompt is in the cache before the others ask for it
        with ThreadPoolExecutor(workers) as pool:
            list(pool.map(one, left[1:]))
    results = [done[i.id] for i in chosen if i.id in done]
    if not ended:
        return End.COMPLETE, f"{len(results)} of {len(chosen)}", results
    worst = next((e for e in ended if e[0] is not End.STUCK), ended[0])
    return worst[0], f"{worst[1]}. {len(results)} of {len(chosen)} have a result", results


def _tuning_version(chosen: list[Item]) -> str:
    kept = [i.model_dump() for i in chosen]
    return hashlib.sha256(json.dumps(kept, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def _one(item: Item, system: str, version: str, rule: str, out: Path) -> Result:
    began = datetime.now(UTC)
    with trace.recorded() as spans, trace.step("eval", "EVALUATOR", item=item.id, system=system):
        with db.connect() as conn:
            outcome, why = SYSTEMS[system](conn, item)
    seconds = (datetime.now(UTC) - began).total_seconds()
    kept = spans()
    with (out / "traces.jsonl").open("a", encoding="utf-8") as file:
        file.write(json.dumps({"item": item.id, "system": system, "spans": kept}, ensure_ascii=False) + "\n")
    passed = outcome in (State.SUPPORTED.value, State.NO_FACT.value)
    wrong = passed if item.label == "false" else outcome not in (State.SUPPORTED.value, WAITS)
    looked = system.startswith("receipts")
    return Result(
        item=item.id,
        system=system,
        set_version=version,
        rule=rule,
        passed=passed,
        outcome=outcome,
        why=why,
        cause=cause(item, kept) if wrong and looked else None,
        lost_by_scan=wrong and item.label == "true" and lost_by_scan(item),
        usd=sum(s["attributes"].get("llm.cost.total", 0) for s in kept),
        seconds=round(seconds, 1),
    )


# --- what it says ----------------------------------------------------------------------------------------


def upper_bound(errors: int, of: int, confidence: float = 0.95) -> float:
    """The highest real rate that could still give so few errors. One side, exact (Clopper-Pearson)."""
    if of == 0 or errors >= of:
        return 1.0
    low, high = errors / of, 1.0
    for _ in range(60):
        rate = (low + high) / 2
        seen = sum(comb(of, k) * rate**k * (1 - rate) ** (of - k) for k in range(errors + 1))
        low, high = (rate, high) if seen > 1 - confidence else (low, rate)
    return high


def summary(group: Group, system: str, results: list[Result], chosen: list[Item]) -> dict[str, Any]:
    label = {i.id: i.label for i in chosen}
    kind = {i.id: i.changed or i.hard_kind for i in chosen}
    false = [r for r in results if label[r.item] == "false"]
    true = [r for r in results if label[r.item] == "true"]
    passed = [r for r in false if r.passed]
    rejected = [r for r in true if not r.passed and r.outcome != WAITS]
    return {
        "group": group,
        "system": system,
        "false": {
            "of": len(false),
            "passed": len(passed),
            "could_be_up_to": round(upper_bound(len(passed), len(false)), 3),
            "wait_for_a_person": sum(r.outcome == WAITS for r in false),
            "which": {r.item: kind[r.item] for r in passed},
        },
        "true": {
            "of": len(true),
            "rejected": len(rejected),
            "could_be_up_to": round(upper_bound(len(rejected), len(true)), 3) if true else None,
            "wait_for_a_person": sum(r.outcome == WAITS for r in true),
            "lost_by_the_scan": sum(r.lost_by_scan for r in rejected),
            "which": [r.item for r in rejected],
        },
        "causes": dict(Counter(r.cause for r in passed + rejected if r.cause)),
        "usd": round(sum(r.usd for r in results), 4),
        "seconds_each": round(sum(r.seconds for r in results) / len(results), 1) if results else None,
        "rule": results[0].rule if results else None,
        "set": results[0].set_version if results else None,
    }


__all__ = ["SYSTEMS", "NotFrozen", "freeze", "items", "run", "summary", "to_review", "upper_bound"]
