"""Compare program outputs exactly and show differences with visible spaces."""

from __future__ import annotations

import difflib

SPACE_MARK = "·"  # middle dot, so trailing and padding spaces are visible


def normalise(output: bytes) -> str:
    """Decode output and unify line endings. Nothing else is forgiven."""
    return output.decode("utf-8", errors="replace").replace("\r\n", "\n")


def diff_outputs(
    expected: bytes, actual: bytes, *, expected_label: str, actual_label: str
) -> str | None:
    """Return ``None`` when both outputs are identical, otherwise a unified diff."""
    left, right = normalise(expected), normalise(actual)
    if left == right:
        return None
    lines = difflib.unified_diff(
        _visible(left), _visible(right), fromfile=expected_label, tofile=actual_label, lineterm=""
    )
    return "\n".join(lines)


def _visible(text: str) -> list[str]:
    lines = [line.replace(" ", SPACE_MARK) for line in text.split("\n")]
    if lines and lines[-1] == "":
        lines.pop()
    else:
        lines.append("<no newline at end>")
    return lines
