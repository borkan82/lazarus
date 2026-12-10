# CLAUDE.md — cobol-modernizer

## What this project is

A self-hosted **COBOL modernization assistant**. It takes legacy COBOL programs and:

1. **Explains** them in plain language
2. **Translates** them into **Python** and **PHP**
3. **Proves** each translation with equivalence tests: the same input must give the same output as the original COBOL
4. **Benchmarks** local LLMs (Ollama) on COBOL understanding and translation

Everything runs locally. No source code is sent to external APIs.

Full design: `docs/architecture.md`. Read it before any change that touches architecture.

## Current phase

**Phase 2 — Verification + PHP target: finished.** Phase 3 has not started; it starts only when I ask for it.

Phase 1 (CLI proof of concept, Python target) is closed on the tooling side. `engine/poc.py` runs the full pipeline: type rules, sandboxes, runtime, repair loop with early stop, and equivalence diff.

**Known gap, carried forward as an open goal:** in whole-program mode no sample passes with `qwen2.5-coder:3b`, and the model ignores repair feedback at temperature 0. In paragraph mode (rule-generated skeleton, default since Phase 2) 4 of 10 sample/target pairs pass (02-savings Python, 03-invoice Python and PHP, 04-stock PHP, each after one repair). Rule checks on each body catch several typical mistakes before it runs, but the model often returns the same body unchanged even when it is told exactly what is wrong (01-payroll PHP, 02-savings PHP); other failures give wrong output that no rule sees (01-payroll and 04-stock Python). Closing this stays a goal, and later work should not hide it.

Phase 2 delivered, all done:
1. Several test cases per sample: `samples/NN-name/cases/<case>/input.txt` + `expected_output.txt` (19 cases over 5 samples). A translation passes only when every case passes.
2. PHP target: `php` sandbox (PHP 8.3 CLI with `bcmath`), `cobol_runtime.php`, versioned prompts, the same repair loop
3. Explain step: versioned `explain.md` prompt, summary per program and per paragraph, checked by rules
4. Five samples (01-payroll, 02-savings, 03-invoice, 04-stock, 05-fxconv)
5. Paragraph mode: rule-generated skeleton, the model writes paragraph bodies, rule checks on each body before it runs (`engine/src/engine/translate/body_checks.py`)

Decisions:
- Model: `qwen2.5-coder:3b` (`OLLAMA_MODEL`). The dev machine has a GTX 1650 Ti with 4 GB of VRAM and about 7 GB of RAM in WSL. Ollama in Docker runs on the GPU (`ollama ps` shows `100% GPU`); it needs a current Docker Desktop and WSL, since with Docker Desktop 4.30 `cuInit` failed and Ollama fell back to the CPU. Don't pull other models without asking.
- Python comes from `uv` (WSL only has 3.8): `uv run --project engine ...`.
- Samples use only `ACCEPT` and `DISPLAY` (no files), so the file I/O decision can wait.
- The repair loop stops early when a repair returns identical code.
- Translation uses paragraph mode by default: rules generate the whole program skeleton (variables, initial VALUEs, one setter per data item with its PIC, record helpers, level-88 helpers, `global` lists, paragraph fall-through) in `engine/src/engine/translate/skeleton*.py`, and the model writes only the paragraph bodies. A repair redoes only the paragraph that crashed, or all of them when the output is wrong. Whole-program mode stays available as `MODE=program`.

Do **not** build yet: the web app, the FastAPI service, the database or the benchmark runner (Phases 3–4). Do not add them until I ask for Phase 3.

Update this section when a phase is finished.

## Architecture (target state)

| Part | Tech | Folder |
|---|---|---|
| Custom web UI + public REST API + job orchestration | PHP 8.3 (no framework), vanilla HTML/CSS/JS | `app/` |
| Job worker | Python, consumes the Redis queue | `engine/` |
| AI engine: parse, chunk, explain, translate, verify, score | Python 3.12, FastAPI | `engine/` |
| LLM runtime | Ollama | container |
| Execution sandboxes | Docker: `gnucobol`, `python`, `php` | `sandboxes/` |
| Storage | PostgreSQL | container |
| Queue / cache | Redis | container |
| Benchmark corpus | `.cbl` + test cases | `samples/` |

Data flow: PHP web app → job pushed to a Redis queue → Python worker / FastAPI engine → Ollama + sandboxes → results in PostgreSQL → PHP web app reads and shows them (the UI polls the job status).

The web app is **custom, with no framework**: no Symfony, no Laravel, no Slim. Use small, well-chosen Composer packages only where writing it yourself makes no sense (e.g. `vlucas/phpdotenv`, `predis/predis`); ask before adding anything else.

Pipeline: parse → resolve COPY books → chunk → explain → map types → translate → verify → repair loop (max N attempts) → score.

## Commands

```bash
make up          # docker compose up -d
make down
make test        # pytest (engine) + phpunit (app)
make lint        # ruff + mypy (engine), php-cs-fixer + phpstan (app)
make bench       # run the benchmark (Phase 4+)

# Phase 1–2
make build                       # build the sandbox images (gnucobol, python, php)
make pull-model                  # pulls $OLLAMA_MODEL (default qwen2.5-coder:3b)
make poc SAMPLE=01-payroll       # = uv run --project engine python engine/poc.py --target python samples/01-payroll
make poc SAMPLE=01-payroll TARGET=php
make poc-all [TARGET=php]        # every sample
make poc ... MODE=program        # whole-program mode, for comparison (default MODE=paragraphs)
make explain SAMPLE=01-payroll   # plain-language explanation, checked by rules
make explain-all
```

`explain.py --reply FILE` checks a saved model reply instead of calling the model, for testing the harness only. An explanation that passes the rule checks is complete (every paragraph explained, no invented names), not proven correct.

`poc.py --translation FILE` checks a given Python or PHP file (matching `--target`) instead of calling the model. It is for testing the harness only and never counts as a translation result.

If a `make` target doesn't exist yet, create it in the `Makefile` instead of running long ad-hoc commands repeatedly.

## Rules that must not be broken

- **No float for money or decimals.** Use `decimal.Decimal` in Python and `bcmath` strings in PHP. COBOL `V`, `COMP-3` and signed numerics must keep exact precision.
- **Map types with rules first.** PIC clauses go through `engine/src/engine/cobol/datatypes.py`. The LLM never decides types on its own. The reference table is in `docs/type-mapping.md`.
- **A translation counts as done only when its equivalence tests pass.** Never mark one correct based on the LLM's own claim or on reading the code.
- **Generated code runs only inside the sandbox containers**, never on the host.
- **Prompts are versioned files** in `engine/src/engine/llm/prompts/`. Change a prompt by editing the file and bumping its version, never by inlining prompt text in code. Store the prompt version with every translation.
- **Outputs are deterministic** for tests and benchmarks: `temperature=0` and a fixed seed where the model supports it.
- **Never edit `expected_output` files in `samples/` to make a test pass.** If the expected output looks wrong, stop and ask me.

## Code conventions

**Python (`engine/`)**
- Python 3.12, full type hints, `mypy --strict` clean
- `ruff` for lint and formatting
- `pytest`; put unit tests for the parser and type mapping next to the code they test, in `engine/tests/`
- `httpx` for calls to Ollama; no LangChain or other heavy LLM frameworks

**Translated Python (output style)**
- Procedural: one function per COBOL paragraph, named in snake_case after the paragraph, and working storage as module-level variables. No classes or dataclasses. This is set in the prompt `translate_python.md`.

**Samples (`samples/NN-name/`)**
- Each sample has `program.cbl` and one or more test cases in `cases/<NN-name>/`, each with `input.txt` and `expected_output.txt`. A translation passes only when every case passes. The programs are written for this repo, so there is no licence question.
- Each `expected_output.txt` is the output of GnuCOBOL, checked by hand against an independent calculation when the case is added
- Cover the edge cases: empty input, boundaries, rounding ties (also negative), and field overflow (GnuCOBOL silently drops high-order digits)

**Translated PHP (output style)**
- Procedural, the same as the Python target: one function per COBOL paragraph, working storage as variables reached through `global`, and `cobol_runtime.php` helpers with `bcmath` strings for numbers. No classes.

**PHP (`app/`), custom with no framework**
- PHP 8.3, `declare(strict_types=1);`, PSR-12, PSR-4 autoloading through Composer
- One entry point, `app/public/index.php`, with a small custom router (`src/Http/Router.php`) that maps method + path to controller methods
- Thin controllers in `src/Controller/`; logic in `src/Service/`; database access in `src/Repository/`
- Simple constructor injection wired in a single `src/bootstrap.php`; no service container library
- PDO with prepared statements only; never concatenate SQL strings
- Plain SQL migrations in `app/migrations/NNN_description.sql`, applied by a small `bin/migrate.php` script; never edit the schema by hand
- Views are plain PHP templates in `app/templates/`, and every output is escaped through an `e()` helper (`htmlspecialchars`)
- Security basics: CSRF token on every form, size and type checks on uploaded `.cbl` files, no user input in shell commands
- Frontend: vanilla HTML/CSS/JS in `app/public/assets/`, with no build step and no frontend framework; `fetch()` calls the PHP JSON API
- PHPUnit; PHPStan at level 8

**General**
- Small, focused commits in conventional style (`feat:`, `fix:`, `test:`, `docs:`)
- Secrets live only in `.env`, never committed. Keep `.env.example` up to date.
- Write comments and docs in English

## How to work in this repo

1. For anything bigger than a small fix, outline the plan in a few lines before writing code.
2. Write or extend tests along with the code, not afterwards.
3. Run `make lint` and `make test` before saying a task is done, and report the result honestly, including failures.
4. If a COBOL construct isn't supported yet (`REDEFINES`, `COMP-3`, report writer, etc.), fail with a clear "unsupported construct" error. Never translate it silently into something approximate.
5. When something is ambiguous, ask instead of guessing, especially about the open decisions below.

## Open decisions (ask before assuming)

- UI: pure vanilla JS, or add htmx for interactivity without a build step?
- File I/O: emulate fixed-width sequential files, or translate them to CSV/DB?
- Which Ollama models go into the first benchmark? (depends on local GPU/RAM)
- Beyond our own small samples: where do realistic, larger programs come from (for the benchmark), and what licence do they have?

When one is decided, move it into the relevant section above and delete it from this list.
