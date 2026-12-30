"""A script and its receipts: the format of docs/script-format.md."""

from datetime import date, datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field

FORMAT = "script-receipts/1"


class State(StrEnum):
    """From the best to the worst. A sentence has the state of its worst fact."""

    NO_FACT = "no_fact"
    SUPPORTED = "supported"
    NEEDS_CONTEXT = "needs_context"
    CONFLICT = "conflict"
    NOT_CHECKED = "not_checked"
    UNSUPPORTED = "unsupported"
    CONTRADICTED = "contradicted"


WORST_LAST = list(State)
WAITS = frozenset((State.NEEDS_CONTEXT, State.CONFLICT))


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Receipt(_Strict):
    """The exact words, and where they are."""

    source: str
    page: int = Field(ge=1, description="Of the file, from 1")
    label: str | None = Field(default=None, description="The number printed on the page")
    fragment: str
    quote: str = Field(min_length=1)


class Review(_Strict):
    """A person saw it and accepts it as it is."""

    by: str
    at: datetime
    note: str = Field(min_length=1)


class Stamp(_Strict):
    """What exactly was checked. If any of it changes, the verdict is worth nothing."""

    text: str = Field(description="Version of the sentence and its facts")
    sources: dict[str, str] = Field(default_factory=dict, description="Version of each source that was read")
    model: str
    rule: str = Field(description="Version of the code and the instructions that check")


class Fact(_Strict):
    text: str = Field(min_length=1)
    state: State = State.NOT_CHECKED
    stamp: Stamp | None = None
    searches: list[str] = Field(
        default_factory=list, description="The fact in the other language. Only to search: it backs nothing"
    )
    cited: list[str] = Field(default_factory=list, description="Fragments that the writer used")
    receipts: list[Receipt] = Field(default_factory=list)
    against: list[Receipt] = Field(default_factory=list, description="Words that say something else")
    why: str = ""
    doubtful_figures: list[str] = Field(default_factory=list, description="Badly read in the scan")
    review: Review | None = None

    @property
    def waits(self) -> bool:
        return self.state in WAITS or (self.state is State.SUPPORTED and bool(self.doubtful_figures))

    @property
    def ready(self) -> bool:
        if self.waits:
            return self.review is not None
        return self.state is State.SUPPORTED


class Sentence(_Strict):
    text: str = Field(min_length=1)
    facts: list[Fact] = Field(default_factory=list)
    no_fact: str | None = Field(default=None, description="Why it needs no source: a question, a transition")
    stamp: Stamp | None = Field(default=None, description="Of its split into facts")
    tries: int = Field(default=0, ge=0, description="How many times it was corrected")
    note: str = Field(default="", description="What the owner has to know about it")

    @property
    def state(self) -> State:
        if not self.facts:
            return State.NO_FACT if self.no_fact else State.NOT_CHECKED
        return max((f.state for f in self.facts), key=WORST_LAST.index)

    @property
    def ready(self) -> bool:
        return all(f.ready for f in self.facts) if self.facts else self.no_fact is not None


class Clash(_Strict):
    """Two sentences that are backed, and cannot both be true or be understood together."""

    first: int = Field(ge=1)
    second: int = Field(ge=1)
    why: str


class Together(_Strict):
    """The last look, at the whole script."""

    stamp: Stamp
    clashes: list[Clash] = Field(default_factory=list)
    review: Review | None = None

    @property
    def ready(self) -> bool:
        return not self.clashes or self.review is not None


class End(StrEnum):
    COMPLETE = "complete"
    NO_BUDGET = "no_budget"
    STUCK = "stuck"
    ENVIRONMENT = "environment"


class RunEnd(_Strict):
    """How the last run ended. A script with none was cut in the middle."""

    end: End
    why: str
    at: datetime


class SourceNote(_Strict):
    id: str
    title: str
    authors: str
    url: str
    read_on: date
    license: str
    text_public: bool
    sha256: str


class Script(_Strict):
    format: Literal["script-receipts/1"] = "script-receipts/1"
    id: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    title: str = Field(min_length=1)
    language: str
    sources: list[SourceNote] = Field(default_factory=list)
    sentences: list[Sentence] = Field(min_length=1)
    only: list[str] | None = Field(default=None, description="If it can only use some of the sources")
    correct: bool = Field(default=False, description="If a sentence that fails can be written again")
    together: Together | None = None
    run: RunEnd | None = None

    @property
    def ready(self) -> bool:
        return all(s.ready for s in self.sentences) and self.together is not None and self.together.ready

    @classmethod
    def load(cls, path: Path) -> Self:
        return cls.model_validate_json(path.read_text(encoding="utf-8"))

    def save(self, path: Path) -> None:
        path.write_text(self.model_dump_json(indent=2) + "\n", encoding="utf-8")


def report(script: Script) -> str:
    """For a person to read: each sentence, its state and its receipts. Nothing is hidden."""
    lines = [f"{script.title}  [{'READY' if script.ready else 'NOT READY'}]", f"Run: {how_it_ended(script)}"]
    for number, sentence in enumerate(script.sentences, 1):
        lines.append(f"\n{number}. {sentence.text}\n   {sentence.state.value.upper()}")
        if sentence.note:
            lines.append(f"   ! {sentence.note}")
        if sentence.no_fact:
            lines.append(f"   {sentence.no_fact}")
        for at, fact in enumerate(sentence.facts, 1):
            seen = f" (seen by {fact.review.by}: {fact.review.note})" if fact.review else ""
            lines.append(f"   {number}.{at} {fact.state.value}{seen}: {fact.text}")
            for mark, receipts in (("+", fact.receipts), ("-", fact.against)):
                lines += [f'       {mark} {r.source}, p. {r.page}: "{r.quote}"' for r in receipts]
            if fact.doubtful_figures:
                lines.append(f"       ! badly read, look at the page: {', '.join(fact.doubtful_figures)}")
            if fact.state is not State.SUPPORTED and fact.why:
                lines.append(f"       {fact.why}")
    if script.together is None:
        lines.append("\nThe whole script: NOT CHECKED")
    elif not script.together.clashes:
        lines.append("\nThe whole script: no sentence denies another one")
    else:
        seen = " (seen by a person)" if script.together.review else ""
        lines.append(f"\nThe whole script: THERE ARE CLASHES{seen}")
        lines += [f"   {c.first} and {c.second}: {c.why}" for c in script.together.clashes]
    return "\n".join(lines)


def how_it_ended(script: Script) -> str:
    if script.run is None:
        return "CUT in the middle. What was checked is saved: continue it with `receipts continue`"
    words = {
        End.COMPLETE: "COMPLETE",
        End.NO_BUDGET: "NO BUDGET",
        End.STUCK: "STUCK",
        End.ENVIRONMENT: "THE ENVIRONMENT FAILED",
    }
    changed = any(s.state is State.NOT_CHECKED for s in script.sentences) or script.together is None
    after = " Something changed after it." if changed and script.run.end is End.COMPLETE else ""
    return f"{words[script.run.end]}. {script.run.why}{after}"
