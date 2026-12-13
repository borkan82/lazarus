"""The rule-generated skeleton, filled with hand-written bodies, passes every case.

This proves the skeleton itself: variables, initial values, setters, record
helpers and program flow. The bodies in skeleton_bodies.json are written for the
harness and never count as model results. The programs run in the python and php
sandbox images (no network, read-only), never on the host. The images must
exist (`make build`); the test is skipped only when Docker is not installed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

from engine.cobol.data_division import read_program
from engine.cobol.procedure import read_paragraphs
from engine.pipeline import sample_text
from engine.runtime import cobol_runtime
from engine.translate import skeleton_php, skeleton_python
from engine.translate.planner import Hole
from engine.translate.skeleton import build_layout, ident

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
BODIES = json.loads((Path(__file__).parent / "skeleton_bodies.json").read_text())
RUNTIME_DIR = Path(cobol_runtime.__file__).parent

TARGETS: dict[str, tuple[ModuleType, str, str, list[str]]] = {
    "python": (skeleton_python, "cobol-modernizer/python", ".py", ["python", "-E", "-s"]),
    "php": (skeleton_php, "cobol-modernizer/php", ".php", ["php"]),
}


def assemble(sample: str, target: str) -> str:
    renderer = TARGETS[target][0]
    source = sample_text(SAMPLES / sample)
    paragraphs = read_paragraphs(source)
    layout = build_layout(source, read_program(source), paragraphs)
    renderer.check(layout)
    bodies = {
        name: renderer.normalise_body(body, ident(name))
        for name, body in BODIES[sample][target].items()
    }
    assembled: str = renderer.render(layout, bodies).code
    return assembled


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker is not installed")
@pytest.mark.parametrize("target", sorted(TARGETS))
@pytest.mark.parametrize("sample", sorted(k for k in BODIES if not k.startswith("_")))
def test_skeleton_with_hand_bodies_passes_every_case(
    sample: str, target: str, tmp_path: Path
) -> None:
    run_cases(sample, target, assemble(sample, target), tmp_path)


def run_cases(sample: str, target: str, code: str, tmp_path: Path) -> None:
    _, image, suffix, command = TARGETS[target]
    inspect = subprocess.run(["docker", "image", "inspect", image], capture_output=True)
    assert inspect.returncode == 0, f"image {image} is missing: run `make build`"

    program = f"translated{suffix}"
    (tmp_path / program).write_text(code)
    shutil.copy(RUNTIME_DIR / f"cobol_runtime{suffix}", tmp_path)
    tmp_path.chmod(0o755)
    for path in tmp_path.iterdir():
        path.chmod(0o644)

    cases = sorted(p for p in (SAMPLES / sample / "cases").iterdir() if p.is_dir())
    assert cases
    for case in cases:
        result = subprocess.run(
            [
                "docker", "run", "--rm", "-i", "--network", "none", "--read-only",
                "--user", "65534:65534", "-v", f"{tmp_path}:/w:ro", "-w", "/w",
                image, *command, f"/w/{program}",
            ],
            input=(case / "input.txt").read_bytes(),
            capture_output=True,
            timeout=60,
            check=False,
        )  # fmt: skip
        assert result.returncode == 0, f"{case.name}: {result.stderr.decode()}"
        expected = (case / "expected_output.txt").read_bytes().replace(b"\r\n", b"\n")
        assert result.stdout == expected, f"{case.name} differs"


def hand_answer(hole: Hole, body: str, renderer: ModuleType) -> str:
    """The expression a hand-written body has where the plan has a hole: the first
    line of the same shape whose middle the answer check accepts."""
    before, _, after = hole.line.partition(hole.placeholder)
    for line in body.splitlines():
        text = line.strip()
        if text.startswith(before) and text.endswith(after) and len(text) > len(before + after):
            answer = text[len(before) : len(text) - len(after)]
            if renderer.answer_problems(answer, hole) is None:
                return answer
    raise AssertionError(f"no usable line like {hole.line!r} in the hand-written body")


def assemble_plans(sample: str, target: str) -> str:
    """Every paragraph written by the planner, its holes filled from the hand bodies."""
    renderer = TARGETS[target][0]
    source = sample_text(SAMPLES / sample)
    paragraphs = read_paragraphs(source)
    layout = build_layout(source, read_program(source), paragraphs)
    bodies = {}
    for paragraph in paragraphs:
        plan = renderer.plan(source, paragraph, layout)
        assert plan is not None, f"{paragraph.name} has no plan"
        hand = BODIES[sample][target][paragraph.name]
        answers = [hand_answer(h, hand, renderer) for h in plan.holes]
        bodies[paragraph.name] = plan.render(answers)
        assert renderer.check_body(bodies[paragraph.name], layout) is None, paragraph.name
    assembled: str = renderer.render(layout, bodies).code
    return assembled


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker is not installed")
@pytest.mark.parametrize("target", sorted(TARGETS))
@pytest.mark.parametrize("sample", sorted(k for k in BODIES if not k.startswith("_")))
def test_plans_with_hand_expressions_pass_every_case(
    sample: str, target: str, tmp_path: Path
) -> None:
    """Expression mode: what rules write around the holes is right on every case."""
    run_cases(sample, target, assemble_plans(sample, target), tmp_path)
