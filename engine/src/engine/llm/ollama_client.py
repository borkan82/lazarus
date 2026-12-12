"""Small Ollama client: one non-streaming /api/generate call, deterministic options."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

DEFAULT_URL = "http://localhost:11434"
# A translation is a few hundred tokens; this stops a model that keeps repeating
# itself long before the HTTP timeout, and the attempt counts as failed.
DEFAULT_MAX_OUTPUT_TOKENS = 2048


class OllamaError(RuntimeError):
    """Ollama could not be reached or returned something unusable."""


@dataclass(frozen=True)
class Generation:
    text: str
    model: str
    prompt_tokens: int
    output_tokens: int
    duration_s: float
    # True when the model hit the output limit before it finished its reply.
    truncated: bool = False


class OllamaClient:
    def __init__(
        self,
        base_url: str = DEFAULT_URL,
        *,
        timeout_s: float = 900.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout_s, transport=transport)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> OllamaClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def generate(
        self,
        *,
        model: str,
        prompt: str,
        seed: int,
        temperature: float = 0.0,
        num_ctx: int = 8192,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
        json_schema: dict[str, Any] | None = None,
        unload: bool = False,
    ) -> Generation:
        """One completion. ``json_schema`` makes Ollama answer with JSON in that shape.

        ``unload`` asks Ollama to unload the model once it has answered, so the next
        request starts a fresh model process (a workaround for a model that only
        partly fits on the GPU and grows in RAM with every new prompt).
        """
        payload: dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": temperature,
                "seed": seed,
                "num_ctx": num_ctx,
                "num_predict": max_output_tokens,
            },
        }
        if json_schema is not None:
            payload["format"] = json_schema
        if unload:
            payload["keep_alive"] = 0
        try:
            response = self._client.post("/api/generate", json=payload)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise OllamaError(f"cannot reach Ollama at {self.base_url}: {exc}") from exc
        except httpx.TimeoutException as exc:
            # Connected, but the answer took too long: a slow model, not a dead server.
            raise OllamaError(
                f"Ollama at {self.base_url} accepted the request but gave no answer within"
                f" {self.timeout_s:.0f} s ({type(exc).__name__})"
            ) from exc
        except httpx.HTTPError as exc:
            raise OllamaError(f"request to Ollama at {self.base_url} failed: {exc}") from exc
        if response.status_code != 200:
            raise OllamaError(f"Ollama returned HTTP {response.status_code}: {response.text[:300]}")

        data: Any = response.json()
        if not isinstance(data, dict) or not isinstance(data.get("response"), str):
            raise OllamaError("Ollama response has no 'response' text")
        return Generation(
            text=data["response"],
            model=str(data.get("model", model)),
            prompt_tokens=int(data.get("prompt_eval_count", 0)),
            output_tokens=int(data.get("eval_count", 0)),
            duration_s=int(data.get("total_duration", 0)) / 1e9,
            truncated=data.get("done_reason") == "length",
        )

    def models(self) -> list[str]:
        """The names of the models Ollama has pulled, sorted."""
        return sorted(self.model_sizes())

    def model_sizes(self) -> dict[str, int | None]:
        """Pulled model name -> size on disk in bytes (None when Ollama does not say)."""
        try:
            response = self._client.get("/api/tags", timeout=10.0)
        except httpx.HTTPError as exc:
            raise OllamaError(f"cannot reach Ollama at {self.base_url}: {exc}") from exc
        if response.status_code != 200:
            raise OllamaError(f"Ollama returned HTTP {response.status_code}: {response.text[:300]}")
        data: Any = response.json()
        models = data.get("models") if isinstance(data, dict) else None
        if not isinstance(models, list):
            raise OllamaError("Ollama response has no 'models' list")
        return {
            str(m["name"]): m["size"] if isinstance(m.get("size"), int) else None
            for m in models
            if isinstance(m, dict) and "name" in m
        }
