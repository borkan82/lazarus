"""The multi-model benchmark: every model x mode x sample x target, several runs.

For each model, run and sample the model first explains the program once
(scored by the rule checks), then translates it in every mode to every target
through the same pipeline as poc.py, with the same repair loop and the same
equivalence tests. The original COBOL runs once per sample, before any model.

Every finished translation is appended to ``results.jsonl`` at once, so a run
that stops (Ctrl+C, Ollama gone) can be resumed with the same benchmark id and
skips what is already there. ``summary.md`` is rewritten at the end.

Loop order is model, run, sample, so a model is loaded once and the GPU is
not switched between models more than needed.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from engine.benchmark.scoring import CellResult, render_markdown, score
from engine.llm.ollama_client import DEFAULT_MAX_OUTPUT_TOKENS, DEFAULT_URL
from engine.pipeline import (
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_SEED,
    LAYOUT_MODES,
    TARGETS,
    WORK_DIR,
    Analysis,
    GenerateJson,
    Settings,
    Workspace,
    analyse,
    explain,
    run_reference,
    sample_copybooks,
    sample_inputs,
    translate,
)
from engine.translate.common import TranslationError
from engine.translate.repair_loop import Case, Generate, LoopResult
from engine.verify.sandbox import Sandbox

RESULTS_FILE = "results.jsonl"
SUMMARY_FILE = "summary.md"
CONFIG_FILE = "config.json"

KIND_EXPLANATION = "explanation"
KIND_TRANSLATION = "translation"

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


class BenchmarkError(RuntimeError):
    """The benchmark cannot start: a bad setting, a missing model, a broken sample."""


@dataclass(frozen=True)
class BenchConfig:
    models: tuple[str, ...]
    modes: tuple[str, ...]
    samples: tuple[Path, ...]  # directories under samples/
    targets: tuple[str, ...] = ("python", "php")
    runs: int = 3
    seed: int = DEFAULT_SEED
    max_attempts: int = DEFAULT_MAX_ATTEMPTS
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS
    ollama_url: str = DEFAULT_URL
    # Models Ollama unloads after every request. This changes how a model is run,
    # not what it answers, so a resume may change it (config.json records it).
    unload_models: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.models:
            raise BenchmarkError("no models given")
        if not self.samples:
            raise BenchmarkError("no samples given")
        for mode in self.modes:
            if mode not in LAYOUT_MODES and mode != "program":
                raise BenchmarkError(f"unknown mode {mode!r}")
        if not self.modes:
            raise BenchmarkError("no modes given")
        for target in self.targets:
            if target not in TARGETS:
                raise BenchmarkError(f"unknown target {target!r}")
        if not self.targets:
            raise BenchmarkError("no targets given")
        if self.runs < 1:
            raise BenchmarkError("runs must be at least 1")
        for model in self.unload_models:
            if model not in self.models:
                raise BenchmarkError(f"unload model {model!r} is not among the models")

    def settings(self, model: str, mode: str) -> Settings:
        return Settings(
            model=model,
            seed=self.seed,
            ollama_url=self.ollama_url,
            max_attempts=self.max_attempts,
            max_output_tokens=self.max_output_tokens,
            mode=mode,
            unload_after_request=model in self.unload_models,
        )

    def record(self) -> dict[str, Any]:
        """The settings a resume must keep: everything but ``unload_models``."""
        data = asdict(self)
        del data["unload_models"]
        data["samples"] = [path.name for path in self.samples]
        result: dict[str, Any] = json.loads(json.dumps(data))  # as config.json holds it
        return result


@dataclass(frozen=True)
class ModelCalls:
    generate: Generate
    generate_json: GenerateJson


# Builds the model calls for one model: Ollama in the CLI, fakes in tests.
CallsFor = Callable[[Settings], ModelCalls]


@dataclass
class Progress:
    """What the CLI prints while the benchmark runs."""

    on_cell: Callable[[CellResult, int, int], None] | None = None  # cell, number, of
    on_explanation: Callable[[str, str, int, bool], None] | None = None  # model, sample, run, ok


@dataclass
class _Sample:
    name: str
    source: str
    cases: list[Case]
    analyses: dict[tuple[str, bool], Analysis] = field(default_factory=dict)  # target, layout


def model_slug(model: str) -> str:
    """``qwen2.5-coder:3b`` -> ``qwen2-5-coder-3b``: safe in a work folder name."""
    return re.sub(r"[^A-Za-z0-9]+", "-", model).strip("-")


def check_bench_id(bench_id: str) -> str:
    if not _ID.match(bench_id):
        raise BenchmarkError(f"unsafe benchmark id {bench_id!r}")
    return bench_id


def cell_key(model: str, mode: str, sample: str, target: str, run: int) -> tuple[str, ...]:
    return (model, mode, sample, target, str(run))


def run_benchmark(
    config: BenchConfig,
    *,
    bench_id: str,
    sandbox: Sandbox,
    calls_for: CallsFor,
    work_root: Path = WORK_DIR,
    progress: Progress | None = None,
    extra_config: dict[str, Any] | None = None,
) -> list[CellResult]:
    """Run (or resume) the benchmark; returns every cell, old and new."""
    check_bench_id(bench_id)
    progress = progress or Progress()
    out = work_root / f"bench-{bench_id}"
    out.mkdir(parents=True, exist_ok=True)
    _write_config(out, config, extra_config or {})
    results = out / RESULTS_FILE
    cells, explanations = load_results(results)
    done = {cell_key(c.model, c.mode, c.sample, c.target, c.run) for c in cells}

    samples = [_prepare(config, path, bench_id, sandbox, work_root) for path in config.samples]
    total = len(config.models) * config.runs * len(samples) * len(config.modes)
    total *= len(config.targets)
    number = len(done)

    for model in config.models:
        slug = model_slug(model)
        for run in range(1, config.runs + 1):
            for sample in samples:
                todo = [
                    (mode, target)
                    for mode in config.modes
                    for target in config.targets
                    if cell_key(model, mode, sample.name, target, run) not in done
                ]
                if not todo:
                    continue
                explanation_ok = explanations.get((model, sample.name, run))
                if explanation_ok is None:
                    explanation_ok = _explain(
                        config,
                        model,
                        sample,
                        run,
                        Workspace(f"b{bench_id}-{slug}-{sample.name}-r{run}", work_root),
                        calls_for,
                    )
                    explanations[(model, sample.name, run)] = explanation_ok
                    _append(
                        results,
                        {
                            "kind": KIND_EXPLANATION,
                            "model": model,
                            "sample": sample.name,
                            "run": run,
                            "passed_checks": explanation_ok,
                        },
                    )
                    if progress.on_explanation is not None:
                        progress.on_explanation(model, sample.name, run, explanation_ok)
                for mode, target in todo:
                    workspace = Workspace(
                        f"b{bench_id}-{slug}-{sample.name}-{mode}-r{run}", work_root
                    )
                    cell, prompts = _translate(
                        config,
                        model,
                        mode,
                        target,
                        run,
                        sample,
                        workspace,
                        sandbox,
                        calls_for,
                        explanation_ok,
                    )
                    cells.append(cell)
                    done.add(cell_key(model, mode, sample.name, target, run))
                    _append(results, cell_line(cell, prompts))
                    number += 1
                    if progress.on_cell is not None:
                        progress.on_cell(cell, number, total)

    write_summary(out, cells)
    return cells


def write_summary(out: Path, cells: list[CellResult] | None = None) -> Path:
    """summary.md from config.json and the results so far (also for a stopped run)."""
    saved = json.loads((out / CONFIG_FILE).read_text(encoding="utf-8"))
    if cells is None:
        cells = load_results(out / RESULTS_FILE)[0]
    notes = summary_notes(saved)
    expected = (
        len(saved["models"])
        * len(saved["modes"])
        * len(saved["samples"])
        * len(saved["targets"])
        * saved["runs"]
    )
    if len(cells) < expected:
        notes.insert(
            0,
            f"**unfinished**: {len(cells)} of {expected} translations; a model with fewer"
            " runs than the others is compared on what it finished",
        )
    title = f"Benchmark {out.name.removeprefix('bench-')}"
    path = out / SUMMARY_FILE
    path.write_text(render_markdown(cells, title=title, notes=notes), "utf-8")
    return path


def summary_notes(saved: dict[str, Any]) -> list[str]:
    """The settings worth reading next to the table, from config.json."""
    notes = [
        f"models: {', '.join(saved['models'])}",
        f"modes: {', '.join(saved['modes'])}; targets: {', '.join(saved['targets'])}",
        f"samples: {', '.join(saved['samples'])}",
        f"{saved['runs']} run(s); temperature 0, seed {saved['seed']},"
        f" up to {saved['max_attempts']} attempts per translation",
        "expression mode asks the model only for COMPUTE expressions and conditions"
        " that rules cannot write; a sample with none (04-stock) passes without a model call",
    ]
    if unloaded := saved.get("unload_models"):
        note = f"unloaded after every request (to stay within RAM): {', '.join(unloaded)}"
        for change in saved.get("unload_changes", []):
            note += f"; from translation {change['from_translation']} on"
        notes.append(note)
    return notes


def _prepare(
    config: BenchConfig, path: Path, bench_id: str, sandbox: Sandbox, work_root: Path
) -> _Sample:
    """Read the sample, check every target can take it, run the original COBOL once."""
    source = (path / "program.cbl").read_text(encoding="utf-8")
    copybooks = sample_copybooks(path)
    sample = _Sample(path.name, source, [])
    for target in config.targets:
        for mode in config.modes:
            layout = mode in LAYOUT_MODES
            if (target, layout) not in sample.analyses:
                sample.analyses[(target, layout)] = analyse(
                    source, copybooks=copybooks, target=TARGETS[target], with_layout=layout
                )
    workspace = Workspace(f"b{bench_id}-ref-{path.name}", work_root)
    workspace.write_program(next(iter(sample.analyses.values())))
    sample.cases = run_reference(sandbox, workspace, sample_inputs(path))
    return sample


def _explain(
    config: BenchConfig,
    model: str,
    sample: _Sample,
    run: int,
    workspace: Workspace,
    calls_for: CallsFor,
) -> bool:
    settings = config.settings(model, config.modes[0])
    analysis = next(iter(sample.analyses.values()))
    outcome = explain(
        name=sample.name,
        analysis=analysis,
        settings=settings,
        workspace=workspace,
        generate=calls_for(settings).generate_json,
        extra={"benchmark_run": run},
    )
    return not outcome.explanation.problems


def _translate(
    config: BenchConfig,
    model: str,
    mode: str,
    target: str,
    run: int,
    sample: _Sample,
    workspace: Workspace,
    sandbox: Sandbox,
    calls_for: CallsFor,
    explanation_ok: bool,
) -> tuple[CellResult, dict[str, Any]]:
    settings = config.settings(model, mode)
    workspace.write_program(next(iter(sample.analyses.values())))
    started = time.monotonic()
    base: dict[str, Any] = {
        "model": model,
        "mode": mode,
        "sample": sample.name,
        "target": target,
        "run": run,
        "cases_total": len(sample.cases),
        "max_attempts": config.max_attempts,
        "explanation_ok": explanation_ok,
    }
    try:
        outcome = translate(
            name=sample.name,
            analysis=sample.analyses[(target, mode in LAYOUT_MODES)],
            target=TARGETS[target],
            cases=sample.cases,
            settings=settings,
            workspace=workspace,
            sandbox=sandbox,
            generate=calls_for(settings).generate,
            extra={"benchmark_run": run},
        )
    except TranslationError as exc:
        cell = CellResult(
            **base,
            passed=False,
            cases_ran=0,
            cases_passed=0,
            attempts_used=0,
            wall_seconds=time.monotonic() - started,
            error=str(exc),
        )
        return cell, {}
    cell = cell_from_loop(outcome.result, base, wall_seconds=time.monotonic() - started)
    prompts = {
        key: value
        for key, value in outcome.record.items()
        if key.endswith("prompt_name") or key.endswith("prompt_version")
    }
    return cell, prompts


def cell_from_loop(result: LoopResult, base: dict[str, Any], *, wall_seconds: float) -> CellResult:
    final = result.final
    return CellResult(
        **base,
        passed=result.passed,
        cases_ran=sum(run.result.ok for run in final.runs),
        cases_passed=sum(run.passed for run in final.runs),
        attempts_used=len(result.attempts),
        output_tokens=sum(a.generation.output_tokens for a in result.attempts),
        prompt_tokens=sum(a.generation.prompt_tokens for a in result.attempts),
        llm_seconds=round(sum(a.generation.duration_s for a in result.attempts), 2),
        wall_seconds=round(wall_seconds, 2),
    )


# --- results.jsonl ------------------------------------------------------------


def cell_line(cell: CellResult, prompts: dict[str, Any]) -> dict[str, Any]:
    parts = score(cell)
    return {
        "kind": KIND_TRANSLATION,
        **asdict(cell),
        "score": round(parts.total, 2),
        "score_parts": asdict(parts),
        "prompts": prompts,
    }


def load_results(
    path: Path,
) -> tuple[list[CellResult], dict[tuple[str, str, int], bool]]:
    """The cells and explanation verdicts of an earlier, maybe unfinished, run."""
    cells: list[CellResult] = []
    explanations: dict[tuple[str, str, int], bool] = {}
    for line in _lines(path):
        if line.get("kind") == KIND_EXPLANATION:
            explanations[(line["model"], line["sample"], int(line["run"]))] = bool(
                line["passed_checks"]
            )
        elif line.get("kind") == KIND_TRANSLATION:
            known = CellResult.__dataclass_fields__
            cells.append(CellResult(**{k: v for k, v in line.items() if k in known}))
    return cells, explanations


def _lines(path: Path) -> Iterator[dict[str, Any]]:
    if not path.exists():
        return
    for number, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not text.strip():
            continue
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise BenchmarkError(f"{path}:{number}: not JSON ({exc.msg})") from exc
        if isinstance(data, dict):
            yield data


def _append(path: Path, data: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(data, sort_keys=True) + "\n")


def _write_config(out: Path, config: BenchConfig, extra: dict[str, Any]) -> None:
    """config.json: the first run writes it; a resume must use the same settings.

    Only ``unload_models`` may change on a resume; the change is noted in
    ``unload_changes`` with the number of translations already done.
    """
    path = out / CONFIG_FILE
    settings = config.record()
    unload = list(config.unload_models)
    if not path.exists():
        data = {**settings, "unload_models": unload, **extra}
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return
    old = json.loads(path.read_text(encoding="utf-8"))
    if {key: old.get(key) for key in settings} != settings:
        raise BenchmarkError(
            f"{path} was written with other settings; resume with the same ones"
            " or start a new benchmark id"
        )
    if old.get("unload_models", []) != unload:
        done = len(load_results(out / RESULTS_FILE)[0])
        old.setdefault("unload_changes", []).append(
            {"from_translation": done + 1, "unload_models": unload}
        )
        old["unload_models"] = unload
        path.write_text(json.dumps(old, indent=2) + "\n", encoding="utf-8")


def missing_models(wanted: Sequence[str], pulled: Sequence[str]) -> list[str]:
    """The wanted models Ollama does not have (``name`` matches ``name:latest``)."""
    have = set(pulled) | {name.removesuffix(":latest") for name in pulled}
    return [model for model in wanted if model not in have]
