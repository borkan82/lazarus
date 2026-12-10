"""Run code inside the sandbox containers defined in docker-compose.yml.

Every run is a fresh ``docker compose run --rm`` container with no network,
a read-only root file system and resource limits. Nothing generated ever runs
on the host.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")

RUN_TIMEOUT_S = 30  # inside the container
CLIENT_TIMEOUT_S = 180  # docker compose itself, including container start


class SandboxError(RuntimeError):
    """Docker itself failed, not the code under test."""


@dataclass(frozen=True)
class RunResult:
    stdout: bytes
    stderr: bytes
    returncode: int
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out


class Sandbox:
    def __init__(self, project_dir: Path) -> None:
        self.project_dir = project_dir
        self.compose_file = project_dir / "docker-compose.yml"

    def run_cobol(self, sample: str, stdin: bytes) -> RunResult:
        """Compile and run ``samples/<sample>/program.cbl`` in the gnucobol sandbox."""
        return self._run("gnucobol", ["run-cobol", f"/samples/{_check(sample)}/program.cbl"], stdin)

    def run_python(self, sample: str, stdin: bytes) -> RunResult:
        """Run ``.work/<sample>/python/translated.py`` in the python sandbox.

        ``-E -s`` ignores PYTHON* variables and user site-packages but, unlike
        ``-I``, keeps the script's own (read-only) directory on ``sys.path`` so
        the translation can import ``cobol_runtime`` copied next to it.
        """
        script = f"/work/{_check(sample)}/python/translated.py"
        command = ["timeout", str(RUN_TIMEOUT_S), "python", "-E", "-s", script]
        return self._run("python", command, stdin)

    def run_php(self, sample: str, stdin: bytes) -> RunResult:
        """Run ``.work/<sample>/php/translated.php`` in the php sandbox.

        The translation requires ``cobol_runtime.php`` copied next to it.
        """
        script = f"/work/{_check(sample)}/php/translated.php"
        command = ["timeout", str(RUN_TIMEOUT_S), "php", script]
        return self._run("php", command, stdin)

    def _run(self, service: str, args: list[str], stdin: bytes) -> RunResult:
        command = [
            "docker",
            "compose",
            "--project-directory",
            str(self.project_dir),
            "-f",
            str(self.compose_file),
            "run",
            "--rm",
            "-T",
            "--no-deps",
            "-e",
            f"RUN_TIMEOUT={RUN_TIMEOUT_S}",
            service,
            *args,
        ]
        try:
            proc = subprocess.run(
                command, input=stdin, capture_output=True, timeout=CLIENT_TIMEOUT_S, check=False
            )
        except FileNotFoundError as exc:
            raise SandboxError("docker is not installed or not on PATH") from exc
        except subprocess.TimeoutExpired as exc:
            return RunResult(_bytes(exc.stdout), _bytes(exc.stderr), -1, timed_out=True)
        return RunResult(
            proc.stdout, proc.stderr, proc.returncode, timed_out=proc.returncode == 124
        )


def _check(name: str) -> str:
    if not _SAFE_NAME.match(name):
        raise SandboxError(f"unsafe sample name {name!r}")
    return name


def _bytes(data: bytes | str | None) -> bytes:
    if data is None:
        return b""
    return data.encode() if isinstance(data, str) else data
