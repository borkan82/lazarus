from __future__ import annotations

from pathlib import Path

import pytest

from engine.verify.sandbox import Sandbox, SandboxError


@pytest.mark.parametrize("name", ["../etc", "a b", "-rf", "x;rm", ""])
def test_unsafe_names_are_rejected_before_docker_runs(name: str) -> None:
    sandbox = Sandbox(Path("/nonexistent"))
    with pytest.raises(SandboxError, match="unsafe"):
        sandbox.run_cobol(name, b"")
    with pytest.raises(SandboxError, match="unsafe"):
        sandbox.run_python(name, b"")
    with pytest.raises(SandboxError, match="unsafe"):
        sandbox.run_php(name, b"")
