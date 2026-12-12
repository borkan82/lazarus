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
        "options": {"temperature": 0.0, "seed": 42, "num_ctx": 8192, "num_predict": 2048},
    }
    assert (result.text, result.prompt_tokens, result.output_tokens) == ("ok", 10, 5)
    assert result.duration_s == 2.5
    assert not result.truncated


def test_output_limit_is_sent_and_a_cut_off_reply_is_flagged() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["options"] = json.loads(request.content)["options"]
        return httpx.Response(
            200, json={"response": "x x x", "eval_count": 7, "done_reason": "length"}
        )

    with OllamaClient("http://ollama", transport=httpx.MockTransport(handler)) as client:
        result = client.generate(model="m", prompt="p", seed=1, max_output_tokens=7)

    assert seen["options"] == {"temperature": 0.0, "seed": 1, "num_ctx": 8192, "num_predict": 7}
    assert result.truncated
    assert result.output_tokens == 7


def test_json_schema_is_sent_as_format() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"response": "{}"})

    schema = {"type": "object", "properties": {"program": {"type": "string"}}}
    with OllamaClient("http://ollama", transport=httpx.MockTransport(handler)) as client:
        client.generate(model="m", prompt="p", seed=1, json_schema=schema)
        assert seen["format"] == schema
        seen.clear()
        client.generate(model="m", prompt="p", seed=1)
        assert "format" not in seen


def test_slow_answer_is_not_reported_as_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with (
        OllamaClient("http://ollama", timeout_s=900, transport=httpx.MockTransport(handler)) as c,
        pytest.raises(OllamaError, match="gave no answer within 900 s") as info,
    ):
        c.generate(model="m", prompt="p", seed=1)
    assert "cannot reach" not in str(info.value)


def test_connect_timeout_is_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    with (
        OllamaClient("http://ollama", transport=httpx.MockTransport(handler)) as c,
        pytest.raises(OllamaError, match="cannot reach Ollama"),
    ):
        c.generate(model="m", prompt="p", seed=1)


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


def test_unload_asks_ollama_to_free_the_model_after_answering() -> None:
    bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"model": "m", "response": "ok"})

    with OllamaClient("http://ollama", transport=httpx.MockTransport(handler)) as client:
        client.generate(model="m", prompt="a", seed=1)
        client.generate(model="m", prompt="b", seed=1, unload=True)

    assert "keep_alive" not in bodies[0]
    assert bodies[1]["keep_alive"] == 0


def test_model_sizes_come_from_the_tags() -> None:
    tags = {"models": [{"name": "b:1", "size": 5}, {"name": "a:2"}, {"size": 1}]}
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=tags))
    with OllamaClient("http://ollama", transport=transport) as client:
        assert client.model_sizes() == {"b:1": 5, "a:2": None}
        assert client.models() == ["a:2", "b:1"]
