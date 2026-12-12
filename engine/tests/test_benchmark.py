"""The benchmark runner and its scoring, with a fake model and a fake sandbox."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from engine.benchmark.runner import (
    CONFIG_FILE,
    RESULTS_FILE,
    SUMMARY_FILE,
    BenchConfig,
    BenchmarkError,
    ModelCalls,
    Progress,
    check_bench_id,
    load_results,
    missing_models,
    model_slug,
    run_benchmark,
    write_summary,
)
from engine.benchmark.scoring import (
    CellResult,
    Score,
    render_markdown,
    repair_score,
    score,
    summarise,
)
from engine.llm.ollama_client import Generation
from engine.pipeline import SAMPLES_DIR, Settings, sample_inputs
from engine.verify.sandbox import RunResult, Sandbox

PAYROLL = SAMPLES_DIR / "01-payroll"


def cell(**changes: Any) -> CellResult:
    values: dict[str, Any] = {
        "model": "m",
        "mode": "expressions",
        "sample": "01-payroll",
        "target": "python",
        "run": 1,
        "passed": True,
        "cases_total": 4,
        "cases_ran": 4,
        "cases_passed": 4,
        "attempts_used": 1,
        "max_attempts": 3,
        "explanation_ok": True,
    }
    values.update(changes)
    return CellResult(**values)


# --- scoring ------------------------------------------------------------------


def test_repair_score_falls_linearly_and_is_zero_without_a_pass() -> None:
    assert repair_score(passed=True, attempts_used=1, max_attempts=3) == 1.0
    assert repair_score(passed=True, attempts_used=2, max_attempts=3) == 0.5
    assert repair_score(passed=True, attempts_used=3, max_attempts=3) == 0.0
    assert repair_score(passed=False, attempts_used=1, max_attempts=3) == 0.0
    assert repair_score(passed=True, attempts_used=1, max_attempts=1) == 1.0
    with pytest.raises(ValueError):
        repair_score(passed=True, attempts_used=4, max_attempts=3)


def test_score_weights_follow_the_method() -> None:
    assert score(cell()).total == pytest.approx(100.0)
    assert Score(1, 0, 0, 0).total == pytest.approx(20.0)
    assert Score(0, 1, 0, 0).total == pytest.approx(50.0)
    assert Score(0, 0, 1, 0).total == pytest.approx(15.0)
    assert Score(0, 0, 0, 1).total == pytest.approx(15.0)
    # ran everywhere, half the cases right, never passed, explanation failed
    half = cell(passed=False, cases_passed=2, attempts_used=3, explanation_ok=False)
    assert score(half).total == pytest.approx(20 + 25)
    # nothing to run (no usable code): only the explanation counts
    none = cell(passed=False, cases_ran=0, cases_passed=0, attempts_used=3)
    assert score(none).total == pytest.approx(15.0)
    assert score(cell(cases_total=0, cases_ran=0, cases_passed=0, passed=False)).total == 15.0


def test_summary_counts_passes_per_run_and_stability() -> None:
    cells = [
        cell(run=1, sample="a"),
        cell(run=1, sample="b", passed=False, cases_passed=0, attempts_used=3),
        cell(run=2, sample="a"),
        cell(run=2, sample="b"),
        cell(model="n", run=1, sample="a"),
        cell(model="n", run=2, sample="a", attempts_used=2),
    ]
    first, second = summarise(cells)
    assert (first.model, first.passes_per_run, first.pairs_per_run) == ("m", (1, 2), 2)
    assert first.passed == 3 and first.pass_rate == 0.75 and not first.stable
    assert (second.model, second.passes_per_run, second.stable) == ("n", (1, 1), True)
    assert second.mean_score == pytest.approx((100 + 92.5) / 2)

    text = render_markdown(cells, title="T", notes=["note one"])
    assert text.startswith("# T\n\n- note one\n")
    assert "| m | expressions | " in text and "| 3/4 | 1/2 / 2/2 | no |" in text
    assert "| m | expressions | b | python | 1/2 |" in text
    assert "could not run" not in text
    broken = render_markdown([cell(passed=False, error="boom")], title="T")
    assert "m expressions 01-payroll python run 1: boom" in broken


def test_names_ids_and_missing_models() -> None:
    assert model_slug("qwen2.5-coder:3b") == "qwen2-5-coder-3b"
    assert check_bench_id("20261212-120000") == "20261212-120000"
    for bad in ("", "../x", "a b", "-x"):
        with pytest.raises(BenchmarkError):
            check_bench_id(bad)
    pulled = ["llama3.2:3b", "qwen2.5-coder:3b", "phi:latest"]
    assert missing_models(["qwen2.5-coder:3b", "phi", "qwen2.5-coder:1.5b"], pulled) == [
        "qwen2.5-coder:1.5b"
    ]


def test_config_refuses_bad_settings() -> None:
    with pytest.raises(BenchmarkError, match="no models"):
        BenchConfig(models=(), modes=("program",), samples=(PAYROLL,))
    with pytest.raises(BenchmarkError, match="unknown mode"):
        BenchConfig(models=("m",), modes=("whole",), samples=(PAYROLL,))
    with pytest.raises(BenchmarkError, match="unknown target"):
        BenchConfig(models=("m",), modes=("program",), samples=(PAYROLL,), targets=("cobol",))
    with pytest.raises(BenchmarkError, match="runs"):
        BenchConfig(models=("m",), modes=("program",), samples=(PAYROLL,), runs=0)


# --- runner -------------------------------------------------------------------


class FakeSandbox(Sandbox):
    """COBOL prints the hand-checked output; a translation does so only when it says GOOD."""

    def __init__(self, work_root: Path) -> None:
        super().__init__(Path("/nonexistent"))
        self.work_root = work_root
        self.expected = {case.stdin: case.expected or b"" for case in sample_inputs(PAYROLL)}
        self.cobol_runs = 0

    def run_cobol(self, key: str, stdin: bytes) -> RunResult:
        self.cobol_runs += 1
        return RunResult(self.expected[stdin], b"", 0)

    def run_python(self, sample: str, stdin: bytes) -> RunResult:
        code = (self.work_root / sample / "python" / "translated.py").read_text("utf-8")
        if "CRASH" in code:
            return RunResult(b"", b"Traceback\nboom\n", 1)
        return RunResult(self.expected[stdin] if "GOOD" in code else b"wrong\n", b"", 0)


class FakeModels:
    """Model "good" writes a passing program, "fixer" passes on the repair, "bad" crashes."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, settings: Settings) -> ModelCalls:
        model = settings.model
        replies = {"good": ["GOOD"], "fixer": ["wrong", "GOOD"], "bad": ["CRASH"]}[model]

        def generate(prompt: str) -> Generation:
            asked = sum(1 for call in self.calls if call == f"{model}:translate")
            self.calls.append(f"{model}:translate")
            text = replies[min(asked % 2, len(replies) - 1)]
            code = f"print('{text}')  # {text}\n"
            return Generation(f"```python\n{code}```", model, 100, 10, 0.5)

        def generate_json(prompt: str, schema: dict[str, Any]) -> Generation:
            self.calls.append(f"{model}:explain")
            return Generation("{}", model, 100, 5, 0.25)

        return ModelCalls(generate, generate_json)


def config(**changes: Any) -> BenchConfig:
    values: dict[str, Any] = {
        "models": ("good", "fixer"),
        "modes": ("program",),
        "samples": (PAYROLL,),
        "targets": ("python",),
        "runs": 2,
    }
    values.update(changes)
    return BenchConfig(**values)


def test_runner_scores_every_cell_and_writes_its_files(tmp_path: Path) -> None:
    sandbox, models = FakeSandbox(tmp_path), FakeModels()
    seen: list[tuple[int, int]] = []

    cells = run_benchmark(
        config(),
        bench_id="t1",
        sandbox=sandbox,
        calls_for=models,
        work_root=tmp_path,
        progress=Progress(on_cell=lambda _c, n, of: seen.append((n, of))),
        extra_config={"git_commit": "abc"},
    )
    assert seen == [(1, 4), (2, 4), (3, 4), (4, 4)]
    assert sandbox.cobol_runs == len(sample_inputs(PAYROLL))  # the original runs once
    assert [(c.model, c.run, c.passed, c.attempts_used) for c in cells] == [
        ("good", 1, True, 1),
        ("good", 2, True, 1),
        ("fixer", 1, True, 2),
        ("fixer", 2, True, 2),
    ]
    assert not any(c.explanation_ok for c in cells)  # "{}" fails the rule checks
    assert [round(score(c).total, 1) for c in cells] == [85.0, 85.0, 77.5, 77.5]
    assert cells[2].output_tokens == 20 and cells[2].llm_seconds == 1.0

    out = tmp_path / "bench-t1"
    lines = [json.loads(text) for text in (out / RESULTS_FILE).read_text().splitlines()]
    assert [line["kind"] for line in lines].count("explanation") == 4
    translation = next(line for line in lines if line["kind"] == "translation")
    assert translation["score"] == 85.0 and translation["prompts"]["prompt_name"]
    assert json.loads((out / CONFIG_FILE).read_text())["git_commit"] == "abc"
    summary = (out / SUMMARY_FILE).read_text()
    assert "| good | program | 85.0 | 2/2 | 1/1 / 1/1 | yes | 0 % |" in summary
    assert (tmp_path / "bt1-good-01-payroll-program-r1" / "python" / "translated.py").exists()
    assert (tmp_path / "bt1-good-01-payroll-r2" / "explain" / "explanation.json").exists()


def test_runner_resumes_without_asking_again(tmp_path: Path) -> None:
    models = FakeModels()
    run_benchmark(
        config(models=("bad",), runs=1),
        bench_id="r",
        sandbox=FakeSandbox(tmp_path),
        calls_for=models,
        work_root=tmp_path,
    )
    asked = len(models.calls)
    cells, explanations = load_results(tmp_path / "bench-r" / RESULTS_FILE)
    assert [(c.passed, c.cases_ran, c.cases_passed) for c in cells] == [(False, 0, 0)]
    assert explanations == {("bad", "01-payroll", 1): False}

    again = run_benchmark(
        config(models=("bad",), runs=1),
        bench_id="r",
        sandbox=FakeSandbox(tmp_path),
        calls_for=models,
        work_root=tmp_path,
    )
    assert len(models.calls) == asked and len(again) == 1

    with pytest.raises(BenchmarkError, match="other settings"):
        run_benchmark(
            config(models=("bad",), runs=2),
            bench_id="r",
            sandbox=FakeSandbox(tmp_path),
            calls_for=models,
            work_root=tmp_path,
        )


def test_unloaded_models_get_the_setting_and_may_change_on_resume(tmp_path: Path) -> None:
    with pytest.raises(BenchmarkError, match="not among the models"):
        config(unload_models=("other",))
    first = config(models=("bad", "good"), runs=1)
    assert not first.settings("bad", "program").unload_after_request
    assert "unload_models" not in first.record()

    models = FakeModels()
    run_benchmark(
        first, bench_id="u", sandbox=FakeSandbox(tmp_path), calls_for=models, work_root=tmp_path
    )
    resumed = config(models=("bad", "good"), runs=1, unload_models=("bad",))
    assert resumed.settings("bad", "program").unload_after_request
    assert not resumed.settings("good", "program").unload_after_request
    run_benchmark(
        resumed, bench_id="u", sandbox=FakeSandbox(tmp_path), calls_for=models, work_root=tmp_path
    )
    saved = json.loads((tmp_path / "bench-u" / CONFIG_FILE).read_text())
    assert saved["unload_models"] == ["bad"]
    assert saved["unload_changes"] == [{"from_translation": 3, "unload_models": ["bad"]}]
    summary = (tmp_path / "bench-u" / SUMMARY_FILE).read_text()
    assert "unloaded after every request (to stay within RAM): bad" in summary


def test_summary_of_a_stopped_benchmark_says_it_is_unfinished(tmp_path: Path) -> None:
    run_benchmark(
        config(models=("good",), runs=1),
        bench_id="s",
        sandbox=FakeSandbox(tmp_path),
        calls_for=FakeModels(),
        work_root=tmp_path,
    )
    out = tmp_path / "bench-s"
    assert "unfinished" not in (out / SUMMARY_FILE).read_text()
    saved = json.loads((out / CONFIG_FILE).read_text())
    saved["runs"] = 3  # as if it had been stopped after run 1
    (out / CONFIG_FILE).write_text(json.dumps(saved))
    text = write_summary(out).read_text()
    assert "**unfinished**: 1 of 3 translations" in text
    assert "| good | program | 85.0 | 1/1 | 1/1 | yes |" in text


def test_an_unfinished_run_is_shown_as_such_and_left_out_of_stability() -> None:
    cells = [
        cell(run=1, sample="a"),
        cell(run=1, sample="b", passed=False, cases_passed=0, attempts_used=3),
        cell(run=2, sample="a", passed=False, cases_passed=0, attempts_used=3),
    ]
    (group,) = summarise(cells)
    assert (group.passes_per_run, group.done_per_run) == ((1, 0), (2, 1))
    assert group.stable
    assert "| 1/2 / 0/1 (unfinished) | yes |" in render_markdown(cells, title="T")
