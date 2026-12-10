from __future__ import annotations

from pathlib import Path

import pytest

from engine.llm.ollama_client import Generation
from engine.pipeline import (
    SAMPLES_DIR,
    TARGETS,
    CaseInput,
    CobolReferenceError,
    Settings,
    Workspace,
    analyse,
    explain,
    run_reference,
    sample_dir,
    sample_inputs,
    translate,
)
from engine.verify.sandbox import RunResult, Sandbox, SandboxError

PAYROLL = SAMPLES_DIR / "01-payroll"


class FakeSandbox(Sandbox):
    """Answers COBOL runs from a table and checks translations by an echo rule."""

    def __init__(self, cobol: dict[bytes, RunResult]) -> None:
        super().__init__(Path("/nonexistent"))
        self.cobol = cobol
        self.keys: list[str] = []

    def run_cobol(self, key: str, stdin: bytes) -> RunResult:
        self.keys.append(key)
        return self.cobol[stdin]

    def run_python(self, sample: str, stdin: bytes) -> RunResult:
        return RunResult(stdin.upper(), b"", 0)


def test_workspace_holds_the_program_and_refuses_unsafe_keys(tmp_path: Path) -> None:
    workspace = Workspace("job-7", tmp_path)
    workspace.write_source("IDENTIFICATION DIVISION.\n")
    assert (tmp_path / "job-7" / "program.cbl").read_text() == "IDENTIFICATION DIVISION.\n"
    old = workspace.dir / "python" / "attempt_1.py"
    old.parent.mkdir()
    old.write_text("old")
    keep = workspace.dir / "python" / "notes.txt"
    keep.write_text("mine")
    assert workspace.fresh("python") == workspace.dir / "python"
    assert not old.exists() and keep.exists()
    for key in ("../x", "a/b", ""):
        with pytest.raises(SandboxError, match="unsafe"):
            Workspace(key, tmp_path)


def test_settings_from_env_and_their_limits() -> None:
    settings = Settings.from_env({"OLLAMA_MODEL": "m", "MAX_ATTEMPTS": "5", "MODE": "program"})
    assert (settings.model, settings.max_attempts, settings.mode, settings.seed) == (
        "m",
        5,
        "program",
        42,
    )
    with pytest.raises(ValueError, match="mode"):
        Settings(mode="lines")
    with pytest.raises(ValueError, match="attempts"):
        Settings(max_attempts=0)


def test_sample_inputs_and_dirs() -> None:
    inputs = sample_inputs(PAYROLL)
    assert [i.name for i in inputs] == ["01-basic", "02-empty", "03-boundaries"]
    assert all(i.expected is not None for i in inputs)
    with pytest.raises(SandboxError, match="directly under"):
        sample_dir(PAYROLL / "cases")


def test_reference_outputs_come_from_cobol_and_must_match_hand_checked_ones(
    tmp_path: Path,
) -> None:
    sandbox = FakeSandbox({b"a": RunResult(b"A\n", b"", 0), b"b": RunResult(b"B\n", b"", 0)})
    workspace = Workspace("job-1", tmp_path)
    seen: list[str] = []
    cases = run_reference(
        sandbox,
        workspace,
        [CaseInput("one", b"a", b"A\n"), CaseInput("two", b"b")],  # "two": an upload
        on_case=lambda test: seen.append(test.name),
    )
    assert [(c.name, c.reference) for c in cases] == [("one", b"A\n"), ("two", b"B\n")]
    assert seen == ["one", "two"] and sandbox.keys == ["job-1", "job-1"]

    with pytest.raises(CobolReferenceError, match="does not match") as wrong:
        run_reference(sandbox, workspace, [CaseInput("one", b"a", b"X\n")])
    assert wrong.value.case == "one" and "-X" in wrong.value.detail


def test_a_cobol_crash_is_reported_with_its_error_output(tmp_path: Path) -> None:
    sandbox = FakeSandbox({b"a": RunResult(b"", b"libcob: error: bad\n", 1)})
    with pytest.raises(CobolReferenceError, match=r"failed on case one \(exit code 1\)") as crash:
        run_reference(sandbox, Workspace("job-1", tmp_path), [CaseInput("one", b"a")])
    assert "libcob: error: bad" in crash.value.detail
    with pytest.raises(SandboxError, match="no test cases"):
        run_reference(sandbox, Workspace("job-1", tmp_path), [])


def test_translate_writes_the_record_and_never_counts_manual_code_as_a_model(
    tmp_path: Path,
) -> None:
    source = (PAYROLL / "program.cbl").read_text()
    analysis = analyse(source)
    cases = run_reference(
        FakeSandbox({b"x\n": RunResult(b"X\n", b"", 0)}),
        Workspace("job-2", tmp_path),
        [CaseInput("one", b"x\n")],
    )
    outcome = translate(
        name="PAYROLL",
        analysis=analysis,
        target=TARGETS["python"],
        cases=cases,
        settings=Settings(),
        workspace=Workspace("job-2", tmp_path),
        sandbox=FakeSandbox({}),
        manual_code="print('irrelevant: the fake sandbox echoes')\n",
        extra={"source_file": "given.py"},
    )
    assert outcome.result.passed
    record = outcome.record
    assert (record["mode"], record["model"], record["status"], record["source_file"]) == (
        "manual",
        "manual",
        "passed",
        "given.py",
    )
    assert (outcome.folder / "translation.json").is_file()
    assert (outcome.folder / "translated.py").is_file()
    assert (outcome.folder / "cobol_runtime.py").is_file()


def test_translate_and_explain_need_exactly_one_source_of_code(tmp_path: Path) -> None:
    analysis = analyse((PAYROLL / "program.cbl").read_text())
    with pytest.raises(ValueError, match="either"):
        translate(
            name="P",
            analysis=analysis,
            target=TARGETS["php"],
            cases=[],
            settings=Settings(),
            workspace=Workspace("k", tmp_path),
            sandbox=FakeSandbox({}),
        )
    with pytest.raises(ValueError, match="layout"):
        translate(
            name="P",
            analysis=analysis,  # analysed without a layout
            target=TARGETS["php"],
            cases=[],
            settings=Settings(),
            workspace=Workspace("k", tmp_path),
            sandbox=FakeSandbox({}),
            generate=lambda prompt: Generation("", "m", 0, 0, 0.0),
        )
    with pytest.raises(ValueError, match="either"):
        explain(
            name="P", analysis=analysis, settings=Settings(), workspace=Workspace("k", tmp_path)
        )


def test_explain_checks_the_reply_and_writes_the_report(tmp_path: Path) -> None:
    analysis = analyse((PAYROLL / "program.cbl").read_text())
    names = [p.name for p in analysis.paragraphs]
    seen: list[dict[str, object]] = []

    def model(prompt: str, schema: dict[str, object]) -> Generation:
        seen.append(schema)
        paragraphs = ", ".join(f'"{n}": "Does the work of this step of the run."' for n in names)
        text = (
            '{"program": "Reads employee records and prints the pay of each one with totals.",'
            f' "paragraphs": {{{paragraphs}}}}}'
        )
        return Generation(text, "qwen", 10, 20, 1.0)

    outcome = explain(
        name="PAYROLL",
        analysis=analysis,
        settings=Settings(),
        workspace=Workspace("job-3", tmp_path),
        generate=model,
    )
    assert outcome.record["model"] == "qwen" and outcome.record["prompt_name"] == "explain"
    assert seen, "the schema went to the model"
    assert (outcome.folder / "explanation.md").is_file()
    assert outcome.explanation.status in ("passed_checks", "failed_checks")
