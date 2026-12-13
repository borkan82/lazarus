"""The explain and translate pipeline, shared by the CLIs and the job worker.

Every run works in a folder ``.work/<key>/`` (key = a sample name, or
``job-<id>`` for the worker) that holds ``program.cbl``; the sandboxes mount
``.work`` read-only, so the original COBOL and its translations run from there:

    analyse()        read the COBOL by rules: PIC types, paragraphs, skeleton
    run_reference()  run the original in the gnucobol sandbox on every test
                     input; its output is the reference (a hand-checked
                     expected output, when there is one, must match it)
    translate()      model + repair loop, writes the files and the record to
                     .work/<key>/<target>/
    explain()        model explanation checked by rules, written to
                     .work/<key>/explain/

Callers print or store the results; nothing here prints.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from engine.cobol.copybooks import Expanded, expand, load_library, work_files
from engine.cobol.data_division import DataItem, read_program, render_type_table
from engine.cobol.datatypes import PictureError, UnsupportedConstructError
from engine.cobol.procedure import Paragraph, read_paragraphs
from engine.explain.explainer import (
    Explanation,
    build_explain_prompt,
    check_explanation,
    explanation_prompt,
    program_words,
    render_markdown,
    response_schema,
)
from engine.llm.ollama_client import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_URL,
    Generation,
    OllamaClient,
)
from engine.llm.prompts import Prompt, load_prompt
from engine.runtime import cobol_runtime
from engine.translate import php_target, python_target, skeleton_php, skeleton_python
from engine.translate.paragraph_mode import ExpressionPrompts, Renderer, paragraph_proposer
from engine.translate.repair_loop import (
    Attempt,
    Case,
    Generate,
    LoopResult,
    Propose,
    clean_stderr,
    run_until_equivalent,
    whole_program_proposer,
)
from engine.translate.skeleton import Layout, build_layout
from engine.verify.diff import diff_outputs
from engine.verify.sandbox import RunResult, Sandbox, SandboxError, check_name

REPO_ROOT = Path(__file__).resolve().parents[3]
SAMPLES_DIR = REPO_ROOT / "samples"
WORK_DIR = REPO_ROOT / ".work"
RUNTIME_DIR = Path(cobol_runtime.__file__).parent

DEFAULT_MODEL = "qwen2.5-coder:3b"
DEFAULT_SEED = 42
DEFAULT_MAX_ATTEMPTS = 3
MODES = ("paragraphs", "expressions", "program")
LAYOUT_MODES = frozenset({"paragraphs", "expressions"})  # modes built on the skeleton


@dataclass(frozen=True)
class Target:
    name: str  # "python" / "php": work folder and record
    label: str  # "Python" / "PHP": messages and diffs
    suffix: str  # file extension of the translation
    fence: str  # code-block language for a given (manual) translation
    runtime: Path  # copied next to every translation
    task_prompt: Callable[[], Prompt]
    repair_prompt: Callable[[], Prompt]
    build_prompt: Callable[..., str]
    extract: Callable[[str], str]
    run: Callable[[Sandbox, str, bytes], RunResult]
    renderer: Renderer  # paragraph mode: the rule-generated skeleton
    check_names: Callable[[Layout], None]
    languages: tuple[str, ...]  # code-block labels of a paragraph body
    paragraph_prompt: str
    paragraph_repair_prompt: str
    paragraph_rule_lines_prompt: str
    expression_prompt: str
    expression_repair_prompt: str

    @property
    def file_name(self) -> str:
        return f"translated{self.suffix}"


TARGETS = {
    "python": Target(
        "python",
        "Python",
        ".py",
        "python",
        RUNTIME_DIR / "cobol_runtime.py",
        python_target.translation_prompt,
        python_target.repair_prompt,
        python_target.build_translation_prompt,
        python_target.extract_python_code,
        lambda sandbox, key, stdin: sandbox.run_python(key, stdin),
        skeleton_python,
        skeleton_python.check,
        ("python", "py", "python3"),
        "translate_paragraph_python",
        "repair_paragraph_python",
        "paragraph_rule_lines_python",
        "translate_expression_python",
        "repair_expression_python",
    ),
    "php": Target(
        "php",
        "PHP",
        ".php",
        "php",
        RUNTIME_DIR / "cobol_runtime.php",
        php_target.translation_prompt,
        php_target.repair_prompt,
        php_target.build_translation_prompt,
        php_target.extract_php_code,
        lambda sandbox, key, stdin: sandbox.run_php(key, stdin),
        skeleton_php,
        skeleton_php.check,
        ("php",),
        "translate_paragraph_php",
        "repair_paragraph_php",
        "paragraph_rule_lines_php",
        "translate_expression_php",
        "repair_expression_php",
    ),
}


@dataclass(frozen=True)
class Settings:
    model: str = DEFAULT_MODEL
    seed: int = DEFAULT_SEED
    ollama_url: str = DEFAULT_URL
    max_attempts: int = DEFAULT_MAX_ATTEMPTS
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS
    mode: str = "expressions"
    unload_after_request: bool = False  # see OllamaClient.generate(unload=...)

    def __post_init__(self) -> None:
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
        if self.max_attempts < 1:
            raise ValueError("max attempts must be at least 1")
        if self.max_output_tokens < 1:
            raise ValueError("max output tokens must be at least 1")

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Settings:
        return cls(
            model=env.get("OLLAMA_MODEL", DEFAULT_MODEL),
            seed=int(env.get("OLLAMA_SEED", DEFAULT_SEED)),
            ollama_url=env.get("OLLAMA_URL", DEFAULT_URL),
            max_attempts=int(env.get("MAX_ATTEMPTS", DEFAULT_MAX_ATTEMPTS)),
            max_output_tokens=int(env.get("MAX_OUTPUT_TOKENS", DEFAULT_MAX_OUTPUT_TOKENS)),
            mode=env.get("MODE", "expressions"),
        )


@dataclass(frozen=True)
class Workspace:
    """``<root>/<key>/``: program.cbl, and one folder per target and for explain."""

    key: str
    root: Path = WORK_DIR

    def __post_init__(self) -> None:
        check_name(self.key)

    @property
    def dir(self) -> Path:
        return self.root / self.key

    def write_source(self, source: str, copybooks: Mapping[str, str] | None = None) -> None:
        """Write ``program.cbl`` and, for GnuCOBOL's ``-I``, ``copybooks/`` (file -> text)."""
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "program.cbl").write_text(source, encoding="utf-8")
        folder = self.dir / "copybooks"
        if folder.is_dir():
            shutil.rmtree(folder)
        if copybooks:
            folder.mkdir()
            for file_name, text in copybooks.items():
                (folder / file_name).write_text(text, encoding="utf-8")

    def write_program(self, analysis: Analysis) -> None:
        """The original program and the copybooks it uses, as GnuCOBOL compiles them."""
        self.write_source(analysis.original, analysis.copybook_files)

    def fresh(self, folder: str) -> Path:
        """``<key>/<folder>/``, emptied of the files an earlier run left there."""
        path = self.dir / folder
        path.mkdir(parents=True, exist_ok=True)
        for pattern in (
            "attempt_*",
            "llm_response*.md",
            "translated.*",
            "skeleton.*",
            "translation.json",
            "explanation.*",
        ):
            for old in path.glob(pattern):
                old.unlink()
        return path


@dataclass(frozen=True)
class Analysis:
    source: str  # the program with its copybooks pasted in: what rules and prompts read
    items: list[DataItem]
    type_table: str
    paragraphs: list[Paragraph]
    layout: Layout | None  # paragraph mode only
    expanded: Expanded | None = None  # the COPY resolution; None when built without one
    given: str | None = None  # the program as given, when it differs from source

    @property
    def original(self) -> str:
        """The program with its COPY statements: what GnuCOBOL compiles."""
        return self.given if self.given is not None else self.source

    @property
    def copybook_files(self) -> dict[str, str]:
        return work_files(self.expanded) if self.expanded is not None else {}

    @property
    def copybooks_sha256(self) -> dict[str, str]:
        return self.expanded.sha256() if self.expanded is not None else {}


def analyse(
    source: str,
    *,
    copybooks: Mapping[str, str] | None = None,
    target: Target | None = None,
    with_layout: bool = False,
) -> Analysis:
    """Resolve COPY, then read the COBOL by rules.

    ``copybooks`` maps copybook names to their text. Raises
    UnsupportedConstructError / PictureError (CopybookError is one), with line
    numbers of the program, or of the copybook the line came from.
    """
    expanded = expand(source, copybooks or {})
    text = expanded.text
    try:
        items = read_program(text)
        paragraphs = read_paragraphs(text)
        layout = None
        if with_layout:
            layout = build_layout(text, items, paragraphs)
            if target is not None:
                target.check_names(layout)
    except UnsupportedConstructError as exc:
        if not expanded.copybooks:
            raise
        raise UnsupportedConstructError(
            expanded.relocate(exc.construct), expanded.relocate(exc.detail)
        ) from exc
    except PictureError as exc:
        if not expanded.copybooks:
            raise
        raise type(exc)(expanded.relocate(str(exc))) from exc
    given = source if text != source else None
    return Analysis(text, items, render_type_table(items), paragraphs, layout, expanded, given)


# --- reference: the original COBOL -------------------------------------------


@dataclass(frozen=True)
class CaseInput:
    name: str
    stdin: bytes
    expected: bytes | None = None  # hand-checked output (samples), else None


class CobolReferenceError(RuntimeError):
    """The original COBOL failed on a case, or did not give the hand-checked output."""

    def __init__(self, case: str, message: str, detail: str) -> None:
        super().__init__(message)
        self.case = case
        self.detail = detail


def run_reference(
    sandbox: Sandbox,
    workspace: Workspace,
    inputs: list[CaseInput],
    on_case: Callable[[CaseInput], None] | None = None,
) -> list[Case]:
    """Run the original on every input; its output is what a translation must print."""
    if not inputs:
        raise SandboxError("no test cases: at least one input is needed")
    cases: list[Case] = []
    for test in inputs:
        result = sandbox.run_cobol(workspace.key, test.stdin)
        if not result.ok:
            reason = "timed out" if result.timed_out else f"exit code {result.returncode}"
            raise CobolReferenceError(
                test.name,
                f"the original COBOL failed on case {test.name} ({reason})",
                clean_stderr(result.stderr)[-2000:],
            )
        if test.expected is not None:
            diff = diff_outputs(
                test.expected, result.stdout, expected_label="expected_output", actual_label="COBOL"
            )
            if diff is not None:
                raise CobolReferenceError(
                    test.name,
                    f"case {test.name}: the COBOL output does not match its expected output;"
                    " check the case by hand (it is never changed by this tool)",
                    diff,
                )
        cases.append(Case(test.name, test.stdin, result.stdout))
        if on_case is not None:
            on_case(test)
    return cases


# --- translate ----------------------------------------------------------------


@dataclass(frozen=True)
class TranslationOutcome:
    record: dict[str, Any]  # as written to translation.json
    result: LoopResult
    folder: Path


def ollama_generate(client: OllamaClient, settings: Settings) -> Generate:
    def generate(prompt: str) -> Generation:
        return client.generate(
            model=settings.model,
            prompt=prompt,
            seed=settings.seed,
            max_output_tokens=settings.max_output_tokens,
            unload=settings.unload_after_request,
        )

    return generate


def translate(
    *,
    name: str,
    analysis: Analysis,
    target: Target,
    cases: list[Case],
    settings: Settings,
    workspace: Workspace,
    sandbox: Sandbox,
    generate: Generate | None = None,
    manual_code: str | None = None,
    on_attempt: Callable[[Attempt], None] | None = None,
    extra: Mapping[str, Any] | None = None,
) -> TranslationOutcome:
    """Translate and prove: the repair loop over every case, with all files written.

    ``manual_code`` checks given code instead of calling the model (harness
    tests only); it never counts as a model result.
    """
    if (generate is None) == (manual_code is None):
        raise ValueError("give either generate or manual_code")
    layout = analysis.layout if manual_code is None else None
    if settings.mode in LAYOUT_MODES and manual_code is None and layout is None:
        raise ValueError(f"{settings.mode} mode needs an analysis with a layout")
    folder = workspace.fresh(target.name)
    source = analysis.source

    if layout is not None:
        task = load_prompt(target.paragraph_prompt)
        repair = load_prompt(target.paragraph_repair_prompt)
        rule_lines: Prompt | None = load_prompt(target.paragraph_rule_lines_prompt)
        expressions = (
            ExpressionPrompts(
                load_prompt(target.expression_prompt), load_prompt(target.expression_repair_prompt)
            )
            if settings.mode == "expressions"
            else None
        )
    else:
        task, repair = target.task_prompt(), target.repair_prompt()
        rule_lines = None
        expressions = None
    record: dict[str, Any] = {
        "sample": name,
        "cobol_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        **_copybook_record(analysis),
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "target": target.name,
        "mode": "manual" if manual_code is not None else settings.mode,
        "runtime_sha256": hashlib.sha256(target.runtime.read_bytes()).hexdigest(),
        **(extra or {}),
    }
    if layout is not None:
        skeleton = target.renderer.render(layout).code
        record["skeleton_sha256"] = hashlib.sha256(skeleton.encode("utf-8")).hexdigest()
        (folder / f"skeleton{target.suffix}").write_text(skeleton, encoding="utf-8")

    def run_code(code: str, stdin: bytes) -> RunResult:
        (folder / target.file_name).write_text(code, encoding="utf-8")
        shutil.copyfile(target.runtime, folder / target.runtime.name)
        return target.run(sandbox, workspace.key, stdin)

    def keep_attempt(attempt: Attempt) -> None:
        (folder / f"llm_response_{attempt.number}.md").write_text(
            attempt.generation.text, encoding="utf-8"
        )
        if attempt.code is not None:
            (folder / f"attempt_{attempt.number}{target.suffix}").write_text(
                attempt.code, encoding="utf-8"
            )
        if on_attempt is not None:
            on_attempt(attempt)

    def proposer(generate_with: Generate) -> Propose:
        if layout is not None:
            assert rule_lines is not None
            return paragraph_proposer(
                layout=layout,
                source=source,
                renderer=target.renderer,
                languages=target.languages,
                task_prompt=task,
                repair_prompt=repair,
                rule_lines_prompt=rule_lines,
                expressions=expressions,
                generate=generate_with,
            )
        return whole_program_proposer(
            task_prompt=task,
            task_text=target.build_prompt(
                task, cobol_source=source, type_table=analysis.type_table
            ),
            repair_prompt=repair,
            generate=generate_with,
            extract=target.extract,
        )

    if manual_code is not None:
        record.update(model="manual")
        manual = Generation(f"```{target.fence}\n{manual_code}```", "manual", 0, 0, 0.0)
        result = run_until_equivalent(
            propose=proposer(lambda _prompt: manual),
            cases=cases,
            run=run_code,
            max_attempts=1,
            target=target.label,
            on_attempt=keep_attempt,
        )
    else:
        assert generate is not None
        record.update(
            model=settings.model,
            prompt_name=task.name,
            prompt_version=task.version,
            prompt_sha256=task.sha256,
            repair_prompt_name=repair.name,
            repair_prompt_version=repair.version,
            repair_prompt_sha256=repair.sha256,
        )
        if rule_lines is not None:
            record.update(
                rule_lines_prompt_name=rule_lines.name,
                rule_lines_prompt_version=rule_lines.version,
                rule_lines_prompt_sha256=rule_lines.sha256,
            )
        if expressions is not None:
            record.update(
                expression_prompt_name=expressions.task.name,
                expression_prompt_version=expressions.task.version,
                expression_prompt_sha256=expressions.task.sha256,
                expression_repair_prompt_name=expressions.repair.name,
                expression_repair_prompt_version=expressions.repair.version,
                expression_repair_prompt_sha256=expressions.repair.sha256,
            )
        record.update(
            seed=settings.seed,
            temperature=0.0,
            max_attempts=settings.max_attempts,
            max_output_tokens=settings.max_output_tokens,
        )
        if settings.unload_after_request:
            record["unload_after_request"] = True
        result = run_until_equivalent(
            propose=proposer(generate),
            cases=cases,
            run=run_code,
            max_attempts=settings.max_attempts,
            target=target.label,
            on_attempt=keep_attempt,
        )

    _finish_record(record, result)
    (folder / "translation.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return TranslationOutcome(record, result, folder)


def prompt_of(attempt: Attempt) -> str:
    return "manual" if attempt.generation.model == "manual" else attempt.prompt_label


def _finish_record(record: dict[str, Any], result: LoopResult) -> None:
    final = result.final
    record.update(
        status="passed" if result.passed else "failed",
        attempts_used=len(result.attempts),
        passed_on_attempt=final.number if result.passed else None,
        stop_reason=result.stop_reason,
        stop_detail=result.stop_detail,
        attempts=[_attempt_record(attempt) for attempt in result.attempts],
    )
    if record.get("model") not in (None, "manual"):
        record["model"] = final.generation.model


def _attempt_record(attempt: Attempt) -> dict[str, Any]:
    generation = attempt.generation
    entry: dict[str, Any] = {
        "number": attempt.number,
        "prompt": prompt_of(attempt),
        "prompt_tokens": generation.prompt_tokens,
        "output_tokens": generation.output_tokens,
        "llm_duration_s": round(generation.duration_s, 2),
        "truncated": generation.truncated,
        "passed": attempt.passed,
    }
    if attempt.extract_error is not None:
        entry["extract_error"] = attempt.extract_error
    if attempt.parts:
        entry["paragraphs"] = [
            {
                "paragraph": part.paragraph,
                "prompt_tokens": part.generation.prompt_tokens,
                "output_tokens": part.generation.output_tokens,
                "llm_duration_s": round(part.generation.duration_s, 2),
                "truncated": part.generation.truncated,
                "error": part.error,
            }
            for part in attempt.parts
        ]
    if attempt.runs:
        entry["cases"] = [
            {
                "case": run.case.name,
                "passed": run.passed,
                "returncode": run.result.returncode,
                "timed_out": run.result.timed_out,
            }
            for run in attempt.runs
        ]
    if not attempt.passed:
        entry["failure"] = attempt.failure()
    return entry


# --- explain ------------------------------------------------------------------


@dataclass(frozen=True)
class ExplanationOutcome:
    record: dict[str, Any]  # as written to explanation.json
    explanation: Explanation
    generation: Generation
    folder: Path


GenerateJson = Callable[[str, dict[str, Any]], Generation]


def ollama_generate_json(client: OllamaClient, settings: Settings) -> GenerateJson:
    def generate(prompt: str, schema: dict[str, Any]) -> Generation:
        return client.generate(
            model=settings.model,
            prompt=prompt,
            seed=settings.seed,
            max_output_tokens=settings.max_output_tokens,
            json_schema=schema,
            unload=settings.unload_after_request,
        )

    return generate


def explain(
    *,
    name: str,
    analysis: Analysis,
    settings: Settings,
    workspace: Workspace,
    generate: GenerateJson | None = None,
    reply_text: str | None = None,
    extra: Mapping[str, Any] | None = None,
) -> ExplanationOutcome:
    """Explain the program and check the explanation by rules.

    ``reply_text`` checks a saved reply instead of calling the model (harness
    tests only). Passing the checks means complete, never correct.
    """
    if (generate is None) == (reply_text is None):
        raise ValueError("give either generate or reply_text")
    source, paragraphs = analysis.source, analysis.paragraphs
    prompt = explanation_prompt()
    record: dict[str, Any] = {
        "sample": name,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "cobol_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        **_copybook_record(analysis),
        "paragraphs_found": [
            {"name": p.name, "line": p.line, "end_line": p.end_line, "performs": list(p.performs)}
            for p in paragraphs
        ],
        **(extra or {}),
    }
    if reply_text is not None:
        generation = Generation(reply_text, "manual", 0, 0, 0.0)
        record.update(model="manual")
        generated_by = "a saved reply (harness test)"
    else:
        assert generate is not None
        schema = response_schema(paragraphs)
        prompt_text = build_explain_prompt(
            prompt, cobol_source=source, type_table=analysis.type_table, paragraphs=paragraphs
        )
        generation = generate(prompt_text, schema)
        record.update(
            model=generation.model,
            prompt_name=prompt.name,
            prompt_version=prompt.version,
            prompt_sha256=prompt.sha256,
            seed=settings.seed,
            temperature=0.0,
            max_output_tokens=settings.max_output_tokens,
            response_schema_sha256=hashlib.sha256(
                json.dumps(schema, sort_keys=True).encode("utf-8")
            ).hexdigest(),
            prompt_tokens=generation.prompt_tokens,
            output_tokens=generation.output_tokens,
            llm_duration_s=round(generation.duration_s, 2),
            truncated=generation.truncated,
        )
        generated_by = f"{generation.model} with {prompt.label}, seed {settings.seed}"

    explanation = check_explanation(generation.text, paragraphs, program_words(source))
    if generation.truncated:
        explanation.problems.insert(0, "the reply was cut off at the output limit")
    record.update(
        status=explanation.status,
        problems=explanation.problems,
        program=explanation.program,
        paragraphs=explanation.paragraphs,
    )

    folder = workspace.fresh("explain")
    (folder / "llm_response.md").write_text(generation.text, encoding="utf-8")
    (folder / "explanation.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    report = render_markdown(
        sample=name, explanation=explanation, paragraphs=paragraphs, generated_by=generated_by
    )
    (folder / "explanation.md").write_text(report, encoding="utf-8")
    return ExplanationOutcome(record, explanation, generation, folder)


def _copybook_record(analysis: Analysis) -> dict[str, Any]:
    """Name the copybooks a record used (its cobol_sha256 is of the expanded text)."""
    used = analysis.copybooks_sha256
    return {"copybooks_sha256": used} if used else {}


# --- samples ------------------------------------------------------------------


def sample_inputs(sample_dir: Path) -> list[CaseInput]:
    """The test cases of a sample: cases/<name>/input.txt + expected_output.txt."""
    inputs = []
    for case_dir in sorted(p for p in (sample_dir / "cases").glob("*") if p.is_dir()):
        try:
            inputs.append(
                CaseInput(
                    case_dir.name,
                    (case_dir / "input.txt").read_bytes(),
                    (case_dir / "expected_output.txt").read_bytes(),
                )
            )
        except FileNotFoundError as exc:
            raise SandboxError(f"missing file {exc.filename}") from exc
    if not inputs:
        raise SandboxError(f"no test cases in {sample_dir / 'cases'}")
    return inputs


def sample_copybooks(sample_dir: Path) -> dict[str, str]:
    """The copybooks of a sample, from ``copybooks/`` (none when the folder is missing)."""
    return load_library(sample_dir / "copybooks")


def sample_text(sample_dir: Path) -> str:
    """A sample's program with its copybooks pasted in: the text the rules read."""
    source = (sample_dir / "program.cbl").read_text(encoding="utf-8")
    return expand(source, sample_copybooks(sample_dir)).text


def sample_dir(path: str | Path) -> Path:
    """A directory directly under samples/, resolved."""
    resolved = Path(path).resolve()
    if resolved.parent != SAMPLES_DIR:
        raise SandboxError(f"{path} is not a directory directly under {SAMPLES_DIR}")
    return resolved
