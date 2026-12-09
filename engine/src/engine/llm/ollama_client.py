"""Small Ollama client: one non-streaming /api/generate call, deterministic options."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

DEFAULT_URL = "http://localhost:11434"


class OllamaError(RuntimeError):
    """Ollama could not be reached or returned something unusable."""


@dataclass(frozen=True)
class Generation:
    text: str
    model: str
    prompt_tokens: int
    output_tokens: int
    duration_s: float


class OllamaClient:
    def __init__(
        self,
        base_url: str = DEFAULT_URL,
        *,
        timeout_s: float = 900.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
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
    ) -> Generation:
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": temperature, "seed": seed, "num_ctx": num_ctx},
        }
        try:
            response = self._client.post("/api/generate", json=payload)
        except httpx.HTTPError as exc:
            raise OllamaError(f"cannot reach Ollama at {self.base_url}: {exc}") from exc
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
        )
