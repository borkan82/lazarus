from __future__ import annotations

import json

import httpx
import pytest

from engine.llm.ollama_client import OllamaClient, OllamaError


def test_generate_sends_deterministic_options() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "m:1",
                "response": "ok",
                "prompt_eval_count": 10,
                "eval_count": 5,
                "total_duration": 2_500_000_000,
            },
        )

    with OllamaClient("http://ollama", transport=httpx.MockTransport(handler)) as client:
        result = client.generate(model="m:1", prompt="hi", seed=42)

    assert seen["path"] == "/api/generate"
    assert seen["body"] == {
        "model": "m:1",
        "prompt": "hi",
        "stream": False,
        "options": {"temperature": 0.0, "seed": 42, "num_ctx": 8192},
    }
    assert (result.text, result.prompt_tokens, result.output_tokens) == ("ok", 10, 5)
    assert result.duration_s == 2.5


def test_http_error_status() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(404, text="model not found"))
    with (
        OllamaClient("http://ollama", transport=transport) as client,
        pytest.raises(OllamaError, match="404: model not found"),
    ):
        client.generate(model="m", prompt="p", seed=1)


def test_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with (
        OllamaClient("http://ollama", transport=httpx.MockTransport(handler)) as client,
        pytest.raises(OllamaError, match="cannot reach Ollama"),
    ):
        client.generate(model="m", prompt="p", seed=1)


def test_missing_response_text() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"done": True}))
    with (
        OllamaClient("http://ollama", transport=transport) as client,
        pytest.raises(OllamaError, match="no 'response'"),
    ):
        client.generate(model="m", prompt="p", seed=1)
