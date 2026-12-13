"""The internal engine API (FastAPI), for the PHP app.

    uvicorn engine.api:app      (the engine-api container, docker-compose.yml)

It answers quick questions only; the slow work (explain, translate) goes
through the Redis queue to the worker, which runs on the host because it
starts the sandboxes. This service runs no generated code and has no Docker
socket.

    GET  /health   the service is up
    GET  /models   the models Ollama has pulled
    POST /parse    can this COBOL source be translated? (rules only, no model)
    GET  /runtime/{target}   the runtime a translation runs with, for the zip export
"""

from __future__ import annotations

import hashlib
import os
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from engine.cobol.datatypes import PictureError, UnsupportedConstructError
from engine.llm.ollama_client import DEFAULT_URL, OllamaClient, OllamaError
from engine.pipeline import TARGETS, analyse

MAX_SOURCE_BYTES = 256 * 1024
MAX_COPYBOOKS = 64

app = FastAPI(title="COBOL modernizer engine", version="0.1.0", docs_url=None, redoc_url=None)


class ParseRequest(BaseModel):
    source: str = Field(max_length=MAX_SOURCE_BYTES)
    # The copybooks of the program's project: name -> text.
    copybooks: dict[str, str] = Field(default_factory=dict, max_length=MAX_COPYBOOKS)


class ParseResult(BaseModel):
    supported: bool
    error: str | None = None
    program_id: str | None = None
    paragraphs: list[str] = []
    data_items: int = 0
    lines: int = 0
    copybooks: list[str] = []  # the copybooks the program COPYs, as it names them


class Runtime(BaseModel):
    target: str
    file_name: str  # the name a translation imports it by
    sha256: str  # as each translation record stores it (runtime_sha256)
    source: str


@app.get("/runtime/{target}")
def runtime(target: str) -> Runtime:
    """The runtime file copied next to every translation of ``target``.

    The app puts it in the zip export, next to the translations whose record
    has the same ``runtime_sha256``: those passed their tests with this file.
    """
    if target not in TARGETS:
        raise HTTPException(status_code=404, detail=f"no target {target!r}")
    path = TARGETS[target].runtime
    data = path.read_bytes()
    return Runtime(
        target=target,
        file_name=path.name,
        sha256=hashlib.sha256(data).hexdigest(),
        source=data.decode("utf-8"),
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/models")
def models() -> dict[str, Any]:
    with OllamaClient(os.environ.get("OLLAMA_URL", DEFAULT_URL), timeout_s=10.0) as client:
        try:
            names = client.models()
        except OllamaError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"models": names, "default": os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:3b")}


@app.post("/parse")
def parse(request: ParseRequest) -> ParseResult:
    """Read the program by rules, as a translation would (paragraph mode, both targets).

    ``supported`` is false with the reason when a construct is not supported
    yet; a supported program can still fail later (the original COBOL might
    not compile, or a translation might not pass its tests).
    """
    source = request.source
    lines = len(source.splitlines())
    if not source.strip():
        return ParseResult(supported=False, error="the source is empty", lines=lines)
    if any(len(text) > MAX_SOURCE_BYTES for text in request.copybooks.values()):
        return ParseResult(supported=False, error="a copybook is too large", lines=lines)
    try:
        analysis = None
        for target in TARGETS.values():
            analysis = analyse(source, copybooks=request.copybooks, target=target, with_layout=True)
    except (UnsupportedConstructError, PictureError) as exc:
        return ParseResult(supported=False, error=str(exc), lines=lines)
    assert analysis is not None and analysis.layout is not None
    return ParseResult(
        supported=True,
        program_id=analysis.layout.program_id,
        paragraphs=[p.name for p in analysis.paragraphs],
        data_items=len(analysis.layout.fields),
        lines=lines,
        copybooks=list(analysis.copybooks_sha256),
    )
