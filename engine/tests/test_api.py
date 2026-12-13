from __future__ import annotations

import hashlib

import httpx
import pytest
from fastapi.testclient import TestClient

from engine import api
from engine.llm.ollama_client import OllamaClient
from engine.pipeline import SAMPLES_DIR, TARGETS

client = TestClient(api.app)


def test_health() -> None:
    assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("sample", ["01-payroll", "05-fxconv"])
def test_parse_a_supported_program(sample: str) -> None:
    source = (SAMPLES_DIR / sample / "program.cbl").read_text()
    data = client.post("/parse", json={"source": source}).json()
    assert data["supported"] is True and data["error"] is None
    assert data["paragraphs"][0] == "MAIN-PARA"
    assert data["data_items"] > 5 and data["lines"] == len(source.splitlines())
    assert data["program_id"] in ("PAYROLL", "FXCONV")


def test_parse_reports_an_unsupported_construct() -> None:
    source = (SAMPLES_DIR / "01-payroll" / "program.cbl").read_text()
    data = client.post(
        "/parse", json={"source": source.replace("PIC 9(3)V99.", "PIC 9(3)V99 COMP-3.", 1)}
    ).json()
    assert data["supported"] is False
    assert "unsupported construct" in data["error"] and "COMP-3" in data["error"]


def test_parse_resolves_copybooks() -> None:
    source = (SAMPLES_DIR / "06-orders" / "program.cbl").read_text()
    books = {
        path.stem: path.read_text()
        for path in (SAMPLES_DIR / "06-orders" / "copybooks").glob("*.cpy")
    }
    data = client.post("/parse", json={"source": source, "copybooks": books}).json()
    assert data["supported"] is True and data["copybooks"] == ["ORDER-REC", "rpt-line"]
    missing = client.post("/parse", json={"source": source}).json()
    assert missing["supported"] is False
    assert missing["error"] == "copybook ORDER-REC not found (COPY at line 20)"


def test_parse_refuses_empty_and_oversized_sources() -> None:
    assert client.post("/parse", json={"source": "  \n"}).json()["error"] == "the source is empty"
    big = "*" * (api.MAX_SOURCE_BYTES + 1)
    assert client.post("/parse", json={"source": big}).status_code == 422


def test_models_lists_what_ollama_has(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": [{"name": "b:1"}, {"name": "a:7b"}]})

    original = OllamaClient.__init__

    def fake_init(self: OllamaClient, base_url: str = "", **kwargs: object) -> None:
        original(self, "http://ollama.test", transport=httpx.MockTransport(handler))

    monkeypatch.setattr(OllamaClient, "__init__", fake_init)
    assert client.get("/models").json()["models"] == ["a:7b", "b:1"]


def test_models_is_502_when_ollama_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    original = OllamaClient.__init__

    def fake_init(self: OllamaClient, base_url: str = "", **kwargs: object) -> None:
        original(self, "http://ollama.test", transport=httpx.MockTransport(handler))

    monkeypatch.setattr(OllamaClient, "__init__", fake_init)
    response = client.get("/models")
    assert response.status_code == 502 and "cannot reach Ollama" in response.json()["detail"]


@pytest.mark.parametrize(
    ("target", "name"), [("python", "cobol_runtime.py"), ("php", "cobol_runtime.php")]
)
def test_runtime_is_the_file_each_translation_runs_with(target: str, name: str) -> None:
    data = client.get(f"/runtime/{target}").json()
    path = TARGETS[target].runtime
    assert data["target"] == target and data["file_name"] == name == path.name
    assert data["source"] == path.read_text(encoding="utf-8")
    assert data["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()


def test_runtime_of_an_unknown_target_is_404() -> None:
    assert client.get("/runtime/cobol").status_code == 404
