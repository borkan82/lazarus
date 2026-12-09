"""Load versioned prompt templates from ``engine/llm/prompts/*.md``.

Each file starts with a front-matter block::

    ---
    name: translate_python
    version: 1
    ---

The body may contain ``{{PLACEHOLDER}}`` markers that :meth:`Prompt.render` fills in.
Change a prompt by editing its file and bumping ``version``.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

PROMPT_DIR = Path(__file__).parent / "prompts"

_FRONT_MATTER = re.compile(r"\A---\n(?P<head>.*?)\n---\n(?P<body>.*)\Z", re.DOTALL)
_PLACEHOLDER = re.compile(r"\{\{([A-Z_]+)\}\}")


class PromptError(ValueError):
    """A prompt file is missing, malformed, or rendered with the wrong values."""


@dataclass(frozen=True)
class Prompt:
    name: str
    version: int
    template: str

    @property
    def placeholders(self) -> frozenset[str]:
        return frozenset(_PLACEHOLDER.findall(self.template))

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.template.encode("utf-8")).hexdigest()

    @property
    def label(self) -> str:
        return f"{self.name}@v{self.version}"

    def render(self, **values: str) -> str:
        missing = self.placeholders - values.keys()
        extra = values.keys() - self.placeholders
        if missing or extra:
            raise PromptError(
                f"prompt {self.label}: missing {sorted(missing)}, unexpected {sorted(extra)}"
            )
        return _PLACEHOLDER.sub(lambda match: values[match.group(1)], self.template)


def load_prompt(name: str, directory: Path = PROMPT_DIR) -> Prompt:
    path = directory / f"{name}.md"
    try:
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    except FileNotFoundError as exc:
        raise PromptError(f"no prompt file {path}") from exc

    match = _FRONT_MATTER.match(text)
    if match is None:
        raise PromptError(f"{path}: missing '---' front matter")
    meta: dict[str, str] = {}
    for line in match.group("head").splitlines():
        key, sep, val = line.partition(":")
        if not sep:
            raise PromptError(f"{path}: bad front-matter line {line!r}")
        meta[key.strip()] = val.strip()

    if meta.get("name") != name:
        raise PromptError(f"{path}: front matter name {meta.get('name')!r} != {name!r}")
    version = meta.get("version", "")
    if not version.isdigit() or int(version) < 1:
        raise PromptError(f"{path}: version must be a positive integer, got {version!r}")
    return Prompt(name=name, version=int(version), template=match.group("body"))
