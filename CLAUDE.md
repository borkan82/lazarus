# CLAUDE.md — Lazarus

## What this project is

**Lazarus** is a self-hosted **COBOL modernization assistant**. It takes legacy COBOL programs and:

1. **Explains** them in plain language
2. **Translates** them into **Python** and **PHP**
3. **Proves** each translation with equivalence tests: the same input must give the same output as the original COBOL
4. **Benchmarks** local LLMs (Ollama) on COBOL understanding and translation

Everything runs locally. No source code is sent to external APIs.

Full design: `docs/architecture.md`. Read it before any change that touches architecture.

## Current phase

**Phase 5 — Polish, finished** (2026-12-13). Every phase of the roadmap is done; the known model gap below stays an open goal. New work starts only when I ask for it.

**Released as v1.0.0 and public** (2026-12-13): https://github.com/borkan82/lazarus, MIT License, release notes in `CHANGELOG.md`. The project was called cobol-modernizer while it was built; its name is now **Lazarus** everywhere (Docker images `lazarus/<service>`, Composer package `lazarus/app`).

Decisions for the public repository (2026-12-13):
- Versions follow SemVer from v1.0.0: a breaking change to the `.env` settings, the `make` commands, the JSON API (`/api/...`) or the database migrations means a new major version. Record every release in `CHANGELOG.md`, and keep the engine version (`engine/pyproject.toml`, `engine/src/engine/api.py`) equal to the release.
- `main` is protected by a ruleset: no direct pushes, no force pushes, a pull request with the `lint-and-test` check passing. Work on a branch and leave the push and the pull request to me unless I ask.
- Composer targets PHP 8.3 (`config.platform.php` in `app/composer.json`), so Composer and Dependabot only pick versions that run on the app image.
- Dependabot updates Composer, uv and GitHub Actions weekly, one grouped pull request per ecosystem. The Docker base images are left out: their tags pin versions this project chose.
- Community files: `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md` (reports to the maintainer's e-mail), `SECURITY.md` (private reporting through GitHub only), issue forms and a pull request template in `.github/`. Never put confidential COBOL in an issue or a sample.
- The web UI is one dark theme (`app/public/assets/css/app.css`, tokens at the top); the Ollama pill in the header reads `GET /api/ollama`.

Phase 1 (CLI proof of concept) is closed on the tooling side and Phase 2 (verification + PHP target) is finished: `engine/poc.py` and `engine/explain.py` run the whole pipeline on the 5 samples, for Python and PHP, in paragraph mode. See `docs/architecture.md` for what each phase delivered.

**Known gap, carried forward as an open goal:** in whole-program mode no sample passes with `qwen2.5-coder:3b`, and the model ignores repair feedback at temperature 0. In paragraph mode (rule-generated skeleton, the default from Phase 2 until expression mode replaced it) 5 of 10 sample/target pairs pass, measured on 2026-12-12 in three full runs with the same result each time, with `translate_paragraph_*` v5, `paragraph_rule_lines_*` v1 and `repair_paragraph_*` v2: 01-payroll Python and PHP (PHP on the second attempt), 03-invoice Python and PHP, 04-stock PHP. Since v5, rules also write ACCEPT, SET ... TO TRUE and PERFORM VARYING inside a paragraph (`translate/rule_lines.py`): such a paragraph gets a starting body with those lines and the other statements as comments, and a body that loses a rule line or deletes a statement is refused before it runs. Compared with v4 (5 of 10, one run), this gained 01-payroll PHP and lost 02-savings Python, where the model deletes the six statements before the loop and ignores the message three times. 02-savings PHP now keeps its rule lines but gets the arithmetic wrong (`mul` for a division, the fee added instead of subtracted). 04-stock Python and 05-fxconv in both targets fail in paragraphs that have no rule lines, with wrong output that no rule sees. **Ollama is not fully deterministic across runs** at temperature 0 with a fixed seed: in one run a byte-identical CALC-PAY prompt lost `rounded=True`, which three reruns did not repeat, so judge a prompt or rule change on several runs, not one. Generating exact MOVE and plain ADD / SUBTRACT by rule as well (branch `experiment/rule-move-arith`, not merged) dropped the result to 2 of 10 in three runs: 02-savings Python passed, but where most of a starting body is already code the model deletes the statements still shown as comments (01-payroll MAIN-PARA lost its PERFORM loop, 03-invoice PRINT-TOTALS its DISPLAYs, CALC-PAY its ROUNDED) and does not fix them on repair. So more rule lines in a mixed code-and-comment body is not the way forward with this model; asking it only for the pieces rules cannot write (an expression, a condition) would be the next design to try, and needs a decision first. Earlier prompt changes moved more than they targeted (v3 and v4 each traded one pair for another), so v5 kept the prompts of paragraphs without rule lines byte-identical to v4. Expression mode passes 9 of 10 in three runs (2026-12-12, `translate_expression_*` v1, `repair_expression_*` v1), but there the model translates only the 9 COMPUTE expressions of the samples, 04-stock needs no model call at all, and the rest is written by rules (proven on every case in `tests/test_skeleton_sandbox.py`). Its one failure, 05-fxconv Python, answers `IN-AMOUNT * WS-RATE` with `in_amount * Decimal("0.0825")`, the example constant of the prompt; the check refuses it and the repair repeats it. Closing this stays a goal, and later work should not hide it.

Phase 3 delivered:
1. Infrastructure: `postgres`, `redis` and `app` (PHP 8.3 + Apache) in Docker Compose, bound to localhost; the custom PHP skeleton (router, request/response, CSRF, `e()`, `bootstrap.php`); `bin/migrate.php` and the first migration; PHPUnit, PHPStan level 8 and php-cs-fixer in `make test` / `make lint`
2. Engine: the pipeline moved out of `poc.py` into a reusable module; `worker.py` consumes jobs from Redis and stores results in PostgreSQL; a minimal FastAPI (`/health`, `/models`, a parse check for uploads)
3. UI: upload a `.cbl` with test inputs, queue explain / translate jobs, poll their status, side-by-side view (COBOL | explanation | Python | PHP) with per-case test results and diffs
4. `bin/import-samples.php` (`make import-samples`) loads the 5 samples into the "Demo samples" project, with their hand-checked expected output

Decisions (still in force):
- First benchmark (decided 2026-12-12): `qwen2.5-coder:3b`, `qwen2.5-coder:1.5b` and `llama3.2:3b`, in paragraph and expression mode, 3 runs each, explanation scored by the rule checks (15 %). These two extra models are the only ones pulled for it.
- Model: `qwen2.5-coder:3b` (`OLLAMA_MODEL`). The dev machine has a GTX 1650 Ti with 4 GB of VRAM and about 7 GB of RAM in WSL. Ollama in Docker runs on the GPU (`ollama ps` shows `100% GPU`); it needs a current Docker Desktop and WSL, since with Docker Desktop 4.30 `cuInit` failed and Ollama fell back to the CPU. Don't pull other models without asking.
- Python comes from `uv` (WSL only has 3.8): `uv run --project engine ...`.
- Samples use only `ACCEPT` and `DISPLAY` (no files), so the file I/O decision can wait.
- The repair loop stops early when a repair returns identical code, and in paragraph mode before a repair whose prompt would repeat (a still-unusable paragraph, or every paragraph asked for, would get the same prompt as last time), since at temperature 0 the reply would repeat too.
- UI: vanilla JS (`fetch()` + polling), no htmx and no frontend framework.
- CI: GitHub Actions, where the repo is hosted (the roadmap once said GitLab). It runs lint and tests only; the benchmark needs Ollama on the GPU and stays a manual `make bench`.
- The job worker runs on the host (`make worker`, with `uv`), like `poc.py`, so no container gets the Docker socket. PostgreSQL and Redis publish their ports on `127.0.0.1` only. The internal FastAPI (`engine-api`) runs in a container: rules only, no generated code, no socket.
- The pipeline lives in `engine/src/engine/pipeline.py`; `poc.py`, `explain.py` and the worker only call it. Every run works in `.work/<key>/` (a sample name or `job-<id>`) with `program.cbl`; all sandboxes mount `.work` read-only.
- Queue protocol: the app inserts the `job` row (status `queued`), then `LPUSH cobol:jobs <id>`; the worker moves the id to `cobol:jobs:working` while it runs it. PostgreSQL holds the status; a job is `done` when the pipeline ran to the end (the translation's own status says whether it passed) and `failed` only when it could not run, with a message for the user.
- Test cases of an uploaded program are inputs only: the reference output is what GnuCOBOL prints for the original program. The samples keep their hand-checked `expected_output.txt`, and the original must still match it.
- No login in Phase 3: the app is local and published on `127.0.0.1` only.
- An upload (`.cbl`/`.cob`/`.cobol`, at most 256 KB, UTF-8 text, 1–16 input files of at most 64 KB) is checked by engine-api `POST /parse` before it is stored: what the pipeline cannot handle is refused with the reason, never stored and failed later. The JSON API takes the CSRF token in `X-CSRF-Token`.
- `predis/predis` is on 3.x: Composer's security advisories block every 2.x release.
- The app container never shows PHP errors to the browser (`display_errors = Off`, errors go to the log).
- PHP tools (Composer, PHPUnit, PHPStan, php-cs-fixer) run inside the `app` container; the PHP in WSL is 7.4.
- Paragraph mode (`MODE=paragraphs`, the default until 2026-12-12): rules generate the whole program skeleton (variables, initial VALUEs, one setter per data item with its PIC, record helpers, level-88 helpers, `global` lists, paragraph fall-through) in `engine/src/engine/translate/skeleton*.py`, and the model writes only the paragraph bodies. A repair redoes only the paragraph that crashed, or all of them when the output is wrong. Whole-program mode stays available as `MODE=program`.
- Expression mode (`MODE=expressions`, `translate/planner.py`) is the default since 2026-12-12, because it passes 9 of 10 against 5 of 10 and its rule-written part is proven on every case: rules write each paragraph whole (statements, blocks, loops, simple conditions), and the model answers one question per COMPUTE expression or non-simple condition, checked by rules (`translate/expression_checks.py`) before it goes in. A paragraph the planner cannot write falls back to paragraph mode. The Phase 4 benchmark should still run paragraph (and program) mode explicitly to measure COBOL translation by the model; in expression mode it would measure little more than expressions. Each translation records its mode.

Phase 4 delivered: the multi-model runner (`make bench`, `engine/bench.py`, `engine/src/engine/benchmark/`), scored as in `docs/benchmark-method.md`; results in `.work/bench-<id>/` (`results.jsonl`, `summary.md`) and in PostgreSQL (`benchmark_run`, `benchmark_score`, migration 002; `make bench-import`). The UI shows them at `/benchmarks` (score table, score chart, heatmap of runs passed), read through `GET /api/benchmarks[/{id}]`. The first results are in the README (2026-12-12; `llama3.2:3b` has one run: it does not fit in 4 GB of VRAM, needs unloading per request to stay within RAM, and was too slow to finish).

Phase 5 delivered: CI on GitHub Actions (`.github/workflows/ci.yml`) runs `make lint` and `make test` on every push and pull request, with the sandbox, app and engine-api images built and PostgreSQL and Redis running; `REQUIRE_SERVICES=1` makes tests that need them fail instead of skip. Copybooks: `engine/src/engine/cobol/copybooks.py` pastes `COPY name.` into the program before the rules read it (see "Copybooks" in `docs/architecture.md`); other forms of COPY stay unsupported. `REDEFINES`: a redefining item shares the record characters of the item it redefines, and every setter reads again the fields whose characters it overwrote (`Layout.overlaps`, see `docs/type-mapping.md`); larger, with VALUE or with OCCURS stays unsupported. `COMP-3`: kept by value with the rules of its plain PIC and its packed size in the record (sample `08-loans`); its bytes are never modelled. Zip export: `GET /projects/{id}/export` (`app/src/Service/ExportService.php`, see "Zip export" in `docs/architecture.md`).

Decisions for the zip export (2026-12-13):
- Only the newest passed translation per program and target goes in; the rest are listed in the zip's README and manifest with the reason, never included.
- The zip is runnable and carries its proof: the original COBOL, copybooks, the test cases with the reference output the translation passed against, `run_tests.sh`, `README.md` and `manifest.json`.
- The PHP app builds it (`ZipArchive`, the `zip` extension in `app/Dockerfile`) and gets the runtime from engine-api `GET /runtime/{target}`.
- A passed translation whose `runtime_sha256` differs from the engine's current runtime is left out, with "translate it again" as the reason.

Decisions for copybooks, `REDEFINES` and `COMP-3` (2026-12-13):
- Copybooks belong to a project (table `copybook`, migration 003), uploaded on the project page; a name the project has is refused, never replaced, because stored programs were checked against it. Samples keep theirs in `samples/NN-name/copybooks/`.
- GnuCOBOL compiles the original with `-I copybooks/`; the rules and prompts read the expanded text. A program without COPY stays byte-identical, so prompts of the other samples do not change.
- `COMP-3` is supported for values only: records stay text, so DISPLAY, MOVE or ACCEPT of a group that holds a COMP-3 field, and REDEFINES over one, fail as unsupported constructs.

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
make up          # docker compose up -d: Ollama, PostgreSQL, Redis, web app on http://127.0.0.1:8080
make down
make test        # pytest (engine) + phpunit (app, in the app container)
make lint        # ruff + mypy (engine), php-cs-fixer + phpstan (app, in the app container)
make bench       # benchmark BENCH_MODELS x BENCH_MODES x samples x targets, BENCH_RUNS runs; BENCH_ID=... resumes
make bench-summary BENCH_ID=...  # summary.md of a stopped benchmark
make bench-import BENCH_ID=...   # load a benchmark into PostgreSQL (again)

# Phase 3
make app-install                 # composer install, in the app container
make migrate                     # apply pending app/migrations/*.sql
make import-samples              # load samples/ into the "Demo samples" project; programs already there are left alone
make worker                      # run queued jobs (on the host); Ctrl+C stops after the current job

# Phase 1–2
make build                       # build the sandbox images (gnucobol, python, php) and the app image
make pull-model                  # pulls $OLLAMA_MODEL (default qwen2.5-coder:3b)
make poc SAMPLE=01-payroll       # = uv run --project engine python engine/poc.py --target python samples/01-payroll
make poc SAMPLE=01-payroll TARGET=php
make poc-all [TARGET=php]        # every sample
make poc ... MODE=paragraphs     # paragraph mode: the model writes each paragraph body (default MODE=expressions)
make poc ... MODE=program        # whole-program mode, for comparison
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
4. If a COBOL construct isn't supported yet (`COMP`, `RENAMES`, report writer, etc.), fail with a clear "unsupported construct" error. Never translate it silently into something approximate.
5. When something is ambiguous, ask instead of guessing, especially about the open decisions below.
6. Never commit to `main` (the ruleset refuses it anyway): branch from an up-to-date `main`, commit there, and tell me what to push.

## Open decisions (ask before assuming)

- File I/O: emulate fixed-width sequential files, or translate them to CSV/DB?
- Beyond our own small samples: where do realistic, larger programs come from (for the benchmark), and what licence do they have?

When one is decided, move it into the relevant section above and delete it from this list.
