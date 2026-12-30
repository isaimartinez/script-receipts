"""The HTTP API. It listens only on this machine unless somebody deploys it on purpose."""

import hmac
import tempfile
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, ValidationError

from receipts import config, db, sources, store, trace, write
from receipts import search as finder
from receipts.script import Script
from receipts.sources import Page, Proposal, Source, SourceError

MAX_FILE = 100 * 1024 * 1024


@asynccontextmanager
async def _life(_: FastAPI) -> AsyncIterator[None]:
    trace.start()
    db.migrate()
    yield
    trace.stop()


app = FastAPI(title="Script Receipts", version="0.1.0", lifespan=_life)


@app.exception_handler(SourceError)
def _source_error(_: Request, error: SourceError) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=422)


@app.exception_handler(store.ScriptError)
def _script_error(_: Request, error: store.ScriptError) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=409)


def _conn() -> Iterator[db.Conn]:
    with db.connect() as conn:
        yield conn


# "function": the transaction ends before the answer is sent, so a 200 is really saved.
Connection = Annotated[db.Conn, Depends(_conn, scope="function")]


def _owner(authorization: Annotated[str | None, Header()] = None) -> str:
    """Approving is of a person. Without a token set, it can only be done in the command line."""
    token = config.owner_token()
    if token is None:
        raise HTTPException(403, "set RECEIPTS_OWNER_TOKEN, or use the command line")
    given = (authorization or "").removeprefix("Bearer ")
    if not hmac.compare_digest(given.encode(), token.encode()):
        raise HTTPException(401, "that is not the token of the owner")
    return "owner"


Owner = Annotated[str, Depends(_owner)]


@app.get("/health")
def health(conn: Connection) -> dict[str, str]:
    conn.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/sources")
def list_sources(conn: Connection) -> list[Source]:
    return sources.every(conn)


@app.post("/sources", status_code=201)
def propose_source(
    conn: Connection,
    owner: Owner,
    proposal: Annotated[str, Form(description="The fields of Proposal, as JSON")],
    file: Annotated[UploadFile, File()],
) -> Source:
    """Saves a source. It stays out of the search until it is approved."""
    try:
        fields = Proposal.model_validate_json(proposal)
    except ValidationError as error:
        raise HTTPException(422, error.errors(include_url=False, include_context=False)) from None
    content = file.file.read(MAX_FILE + 1)
    if len(content) > MAX_FILE:
        raise HTTPException(413, "the file is over 100 MB")
    with tempfile.TemporaryDirectory() as folder:
        # Only the extension of the name is used, so the name cannot choose a path.
        path = Path(folder) / f"source{Path(file.filename or '').suffix.lower()}"
        path.write_bytes(content)
        return sources.propose(conn, fields, path)


@app.post("/sources/{source_id}/approval")
def approve_source(conn: Connection, owner: Owner, source_id: str) -> Source:
    return sources.approve(conn, source_id, owner)


@app.delete("/sources/{source_id}/approval")
def end_approval(conn: Connection, owner: Owner, source_id: str) -> Source:
    return sources.end_approval(conn, source_id)


@app.get("/sources/{source_id}/pages/{number}")
def read_page(conn: Connection, source_id: str, number: int) -> Page:
    return sources.page(conn, source_id, number)


@app.get("/sources/{source_id}/pages/{number}/image", response_class=Response)
def read_page_image(conn: Connection, source_id: str, number: int) -> Response:
    return Response(sources.page_image(conn, source_id, number), media_type="image/png")


class Seen(BaseModel):
    read_as: str = Field(min_length=1)
    really: str = Field(min_length=1)


@app.post("/sources/{source_id}/pages/{number}/figures", status_code=204)
def see_figure(conn: Connection, owner: Owner, source_id: str, number: int, seen: Seen) -> None:
    sources.see_figure(conn, source_id, number, seen.read_as, seen.really, owner)


class Topic(BaseModel):
    topic: str = Field(min_length=3, max_length=1000)
    language: Literal["en", "es"] = "es"
    seconds: int = Field(default=30, ge=10, le=180)


class Written(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    sentences: list[str] = Field(min_length=1, max_length=60)
    language: Literal["en", "es"] = "es"


# What costs money asks for the token of the owner.
@app.post("/scripts", status_code=201)
def write_script(conn: Connection, owner: Owner, asked: Topic) -> Script:
    try:
        return write.write(
            conn, asked.topic, language=asked.language, seconds=asked.seconds, workers=write.AT_ONCE
        )
    except write.NotStarted as stopped:
        detail = {"end": stopped.ended.end.value, "why": stopped.ended.why}
        raise HTTPException(503, detail) from None


@app.post("/scripts/check", status_code=201)
def check_script(conn: Connection, owner: Owner, asked: Written) -> Script:
    return write.check_script(
        conn, asked.title, asked.sentences, language=asked.language, workers=write.AT_ONCE
    )


@app.post("/scripts/{script_id}/continue")
def continue_script(conn: Connection, owner: Owner, script_id: str) -> Script:
    return write.go_on(conn, store.load(conn, script_id), write.AT_ONCE)


@app.get("/scripts/{script_id}")
def read_script(conn: Connection, script_id: str) -> Script:
    return store.load(conn, script_id)


@app.get("/scripts/{script_id}/export")
def export_script(conn: Connection, script_id: str) -> dict[str, Any]:
    return store.storyboard(conn, store.load(conn, script_id))


@app.get("/search")
def search(
    conn: Connection,
    q: Annotated[str, Query(min_length=1, max_length=2000)],
    limit: Annotated[int, Query(ge=1, le=30)] = 8,
    source: Annotated[list[str] | None, Query()] = None,
) -> list[finder.Found]:
    return finder.search(conn, q, limit, source)
