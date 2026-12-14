# Architecture: Lazarus, the COBOL modernization assistant

> **Lazarus** was called cobol-modernizer while it was built.
> This is the target design plus what is built today. Project rules and
> conventions are in `CLAUDE.md`, the PIC type rules in `docs/type-mapping.md`.

## 1. Goal

A self-hosted tool that takes legacy COBOL programs and:

1. **Explains** them in plain language (per program, per paragraph, per data structure)
2. **Translates** them into **Python** and **PHP**
3. **Proves** each translation with equivalence tests: the same input must give the same output as the original COBOL
4. **Benchmarks** local LLMs (via Ollama) on COBOL understanding and translation

Everything runs locally and no code leaves the machine. This matters because
real COBOL is usually confidential business logic.

---

## 2. High-level architecture (target)

```
                 ┌──────────────────────────────┐
  Browser / CI ─▶│  PHP: custom web app + API   │
                 │  UI, projects, jobs, results │
                 └──────────────┬───────────────┘
                                │ Redis job queue
                                ▼
                 ┌──────────────────────────────┐
                 │  Python: worker + FastAPI    │
                 │  parse · explain · translate │
                 │  · verify · score            │
                 └───┬──────────────┬───────────┘
                     │              │
                     ▼              ▼
               ┌──────────┐   ┌──────────────────────┐
               │  Ollama  │   │  Sandboxes (Docker)  │
               │  models  │   │  gnucobol · python · │
               └──────────┘   │  php: run & compare  │
                              └──────────────────────┘

   Shared: PostgreSQL (data) · Redis (queue, cache)
```

Data flow: the PHP web app pushes a job onto a Redis queue → the Python worker
(using the engine) does the work with Ollama and the sandboxes → results go to
PostgreSQL → the PHP app reads and shows them, and the UI polls the job status.

### Responsibility split

| Layer | Tech | Responsibility |
|---|---|---|
| Web app & public API | PHP 8.3, custom with no framework; vanilla HTML/CSS/JS | UI, auth, projects, upload, job orchestration, results, REST API |
| Job worker | Python, consumes the Redis queue | Runs pipeline jobs |
| AI engine | Python 3.12, FastAPI | COBOL parsing, chunking, prompting, translation, verification, scoring |
| LLM runtime | Ollama | Local models (Qwen Coder, DeepSeek Coder, Llama, Mistral, …) |
| Execution sandboxes | Docker | Run the original COBOL and the generated Python/PHP in isolation |
| Storage | PostgreSQL | Programs, translations, test cases, runs, scores |
| Queue / cache | Redis | Job queue (PHP pushes, Python worker consumes), prompt/result cache |

The web app uses **no framework** (no Symfony, Laravel or Slim). Small Composer
packages are allowed where writing it yourself makes no sense
(`vlucas/phpdotenv`, `predis/predis`); anything else needs agreement first.

---

## 3. What is built (Phases 1–3)

```
engine/poc.py  --target python|php  [--mode paragraphs|program]  samples/01-payroll
   │
   ├─1─ read COBOL → reject unsupported constructs → PIC types by rules → type table
   ├─2─ run the original in the gnucobol sandbox on every test case;
   │       each output must match the case's expected_output.txt
   ├─3─ paragraphs mode: rules generate the program skeleton, Ollama
   │       writes one paragraph body per call (prompt + helper list + paragraph);
   │    expressions mode (default): rules write each paragraph whole; Ollama answers one
   │       question per COMPUTE expression or non-simple condition (a hole);
   │    program mode: Ollama writes the whole program (prompt + types + source)
   │       temperature 0, fixed seed
   └─4─ run it in the python or php sandbox on every case → ✅ or a diff;
           on failure, repair with the error (stops early on identical code, or before a repeated prompt);
           paragraphs mode repairs only the paragraph that crashed, else all
           result record in .work/<sample>/<target>/translation.json

engine/explain.py  samples/01-payroll
   │
   ├─1─ read COBOL → PIC types and paragraphs (with their PERFORMs) by rules
   ├─2─ Ollama: explain.md + paragraph list + type table + source → JSON
   │       in a schema with one entry per paragraph; temperature 0, fixed seed
   └─3─ rule checks: valid JSON, every paragraph once, no empty summaries,
           no COBOL-style names that are not in the program
           → .work/<sample>/explain/explanation.{md,json}
```

An explanation cannot be proven like a translation. Passing the rule checks
means it is complete and names only things that exist; the text is reported as
a draft, never as correct.

| Part | Where | Notes |
|---|---|---|
| COBOL reader | `engine/src/engine/cobol/data_division.py` | Fixed/free format, tokenizer, DATA DIVISION tree with offsets; fails with "unsupported construct" for anything not handled |
| Paragraph reader | `engine/src/engine/cobol/procedure.py` | PROCEDURE DIVISION paragraphs, line ranges and out-of-line PERFORM targets; sections, DECLARATIVES and PERFORM … THRU are unsupported constructs |
| Explain step | `engine/src/engine/explain/explainer.py`, `engine/explain.py` | Prompt, JSON schema for Ollama's `format`, rule checks, Markdown report |
| PIC type rules | `engine/src/engine/cobol/datatypes.py` | The only place types are decided (see `docs/type-mapping.md`) |
| COBOL runtime | `engine/src/engine/runtime/cobol_runtime.py` | Standard library only. `store`, `edit`, `unpack`, `accept`, `display`, … reproduce GnuCOBOL behaviour, measured against GnuCOBOL 3.1.2. Copied next to each translation |
| PHP runtime | `engine/src/engine/runtime/cobol_runtime.php` | The same helpers with `bcmath` strings, plus `add`/`sub`/`mul`/`div`/`cmp`; checked against the same vectors as the Python runtime (`engine/tests/runtime_vectors.json`) |
| Targets | `engine/src/engine/translate/python_target.py`, `php_target.py` | Prompt building and code extraction per language; the repair loop is shared |
| Skeleton | `engine/src/engine/translate/skeleton.py`, `skeleton_python.py`, `skeleton_php.py` | Rules write everything but the paragraph bodies: variables with initial VALUEs, one setter per item that applies its PIC, each record's characters kept as stored with field setters writing into them, level-88 helpers, `global` lists, paragraph fall-through. Proven with hand-written bodies on every case (`tests/test_skeleton_sandbox.py`) |
| Paragraph mode | `engine/src/engine/translate/paragraph_mode.py` | One model call per paragraph body; repairs only the paragraphs that need it |
| Rule lines | `engine/src/engine/cobol/statements.py`, `engine/src/engine/translate/rule_lines.py` | Rules translate ACCEPT, SET ... TO TRUE and PERFORM VARYING (when its UNTIL is a simple comparison or a condition name) inside a paragraph. Such a paragraph gets a starting body (prompt `paragraph_rule_lines_*`): the rule lines as code, every other statement as a comment, nested as in the COBOL. The body must keep every rule line in order (in Python, a loop's lines indented under it) and give at least one line of code per statement comment. A paragraph the statement splitter cannot structure has no starting body |
| Expression mode | `engine/src/engine/translate/planner.py`, `expression_checks.py` | `MODE=expressions`. The planner writes a whole paragraph body by rules (exact MOVE, plain ADD / SUBTRACT / MULTIPLY / DIVIDE, DISPLAY, ACCEPT, SET TO TRUE, PERFORM, PERFORM UNTIL / VARYING, IF, EVALUATE, STOP RUN, simple conditions) and leaves a hole for each COMPUTE expression and each condition that is not a simple comparison. The model answers one hole per call (prompts `translate_expression_*`, `repair_expression_*`); rules check the answer (one expression, exactly the data items and numbers of the COBOL, no float, in PHP no arithmetic operators) before it goes in. A paragraph with a statement the planner does not know is translated in paragraph mode. Proven with the hand-written expressions on every case (`tests/test_skeleton_sandbox.py`) |
| Body checks | `engine/src/engine/translate/body_checks.py`, `paragraph_mode.cobol_left_in` | Rule checks on each body before it runs: COBOL words left in, a skeleton function used without a call or given the wrong arguments, an assignment to a data item, and in PHP `+ - * / %` on numbers or an undefined variable. They only report: a body that fails is not run, and goes back to the model with the message |
| Prompts | `engine/src/engine/llm/prompts/*.md` | Front matter with `name` and `version`; the worked examples in `translate_python.md` and `translate_php.md` are checked by unit tests |
| Ollama client | `engine/src/engine/llm/ollama_client.py` | `httpx`, one non-streaming call, `temperature=0`, fixed seed |
| Sandboxes | `sandboxes/gnucobol`, `sandboxes/python`, `sandboxes/php` (PHP 8.3 CLI + `bcmath`), `docker-compose.yml` | A fresh `docker compose run --rm` per run |
| Output diff | `engine/src/engine/verify/diff.py` | Exact byte comparison (only CRLF/LF is forgiven); spaces shown as `·` |

### Service (Phase 3)

```
PHP app ──INSERT job (queued)──▶ PostgreSQL ◀──claim / results── worker (host)
   │                                                               ▲  │
   └──LPUSH cobol:jobs <id>──▶ Redis ──BLMOVE → cobol:jobs:working─┘  │
   └──HTTP /parse, /models──▶ engine-api (container, rules only)      ▼
                                                     engine.pipeline → Ollama, sandboxes
```

| Part | Where | Notes |
|---|---|---|
| Pipeline | `engine/src/engine/pipeline.py` | analyse, run_reference, translate, explain; shared by `poc.py`, `explain.py` and the worker. Each run works in `.work/<key>/` with `program.cbl` |
| Worker | `engine/src/engine/jobs/worker.py` (`make worker`) | On the host, one job at a time. Stores explanations, translations and their test runs; a stopped worker's jobs are put back on start |
| Queue | `engine/src/engine/jobs/queue.py` | `LPUSH cobol:jobs`, `BLMOVE` to `cobol:jobs:working` while running |
| Store | `engine/src/engine/jobs/store.py` | psycopg, parameters only; schema from `app/migrations/` |
| Engine API | `engine/src/engine/api.py`, `engine/Dockerfile` | `GET /health`, `GET /models`, `POST /parse` (supported or not, with the reason), `GET /runtime/{target}` |
| Upload | `app/src/Service/ProgramService.php` | `.cbl`/`.cob`/`.cobol`, at most 256 KB, UTF-8 text; checked by `POST /parse` before it is stored, so a program the pipeline cannot handle is refused with the reason. Test inputs: 1–16 files of at most 64 KB, stored with no expected output |
| Jobs | `app/src/Service/JobService.php`, `RedisJobQueue.php` | Insert the row, then `LPUSH`; an active job of the same kind and target is given back instead of a second one; if Redis is down the job is marked `failed` with a message |
| Program page | `app/templates/program.php`, `app/public/assets/js/program.js` | COBOL, explanation, Python and PHP side by side; per-case test results with the diff, the reference and the stderr. The script polls `/api/programs/{id}/jobs` every 3 s while a job is active and reloads when one finishes |
| Zip export | `app/src/Service/ExportService.php` | `GET /projects/{id}/export`, a link on the project page. See "Zip export" below |
| Wiring | `app/src/Application.php` | Builds controllers, services and routes; `bootstrap.php` passes the real session, engine client and queue, tests pass fakes |

### Zip export

A project downloads as `<project>.zip` with one top folder. Only proven code
goes in: for each program and target, the newest translation with status
`passed`, even when a newer one failed. The app builds it with `ZipArchive`
(the `zip` extension in `app/Dockerfile`):

```
<project>/
├── README.md        # what passed per program and target, and why the rest is missing
├── manifest.json    # every file's SHA-256; model, mode, prompt version, attempts per translation
├── run_tests.sh     # runs every translation on its cases and diffs (python3 / php needed)
├── copybooks/       # the project's copybooks
└── <program>/
    ├── cobol/program.cbl
    ├── python/program.py + cobol_runtime.py
    ├── php/program.php + cobol_runtime.php
    └── tests/<case>/input.txt + expected_output.txt
```

- The runtime comes from engine-api `GET /runtime/{target}`. A passed
  translation whose record has another `runtime_sha256` is left out ("translate
  it again"): it was proven with a runtime the app no longer has. So is one
  whose test runs do not cover every test case.
- `expected_output.txt` is the reference the translation passed against (the
  `test_run.reference`, GnuCOBOL's output), so a program with no exported
  translation gets no `tests/`.
- Every path is made from letters, digits, `-` and `_` (`ExportService::slug`),
  never taken from a name as given; clashes get the row id appended.
- Programs without a passed translation are still listed, and their COBOL is
  included. The engine API is called only when a passed translation needs a
  runtime; if it is down then, the export answers 503.

### Sandbox isolation

Every run is a fresh container with `network_mode: none`, a read-only root file
system, a tmpfs `/tmp`, user `nobody`, all capabilities dropped,
`no-new-privileges`, 256 MB memory, 64 processes and 1 CPU. A 30 s timeout
runs inside the container and a client-side timeout runs outside it.
Generated code never runs on the host.

### Translation record

Each run writes `.work/<sample>/<target>/translation.json` with: model, prompt name,
version and SHA-256, seed, temperature, output token limit, token counts, duration,
whether a reply was cut off at the limit (a cut-off reply is never run), the SHA-256 of
the COBOL source and the runtime, and the status (`passed` / `failed`, from the
equivalence check only) with the diff.

---

## 4. Repository structure

Target layout. Items marked † exist today.

```
lazarus/
├── README.md †
├── CLAUDE.md †
├── docker-compose.yml †
├── .env.example †
├── .github/workflows/ci.yml †    # lint + test on every push and pull request
├── Makefile †                    # make up, test, lint, poc, poc-all, bench
│
├── app/ †                        # PHP: custom, no framework
│   ├── composer.json †           # PSR-4 autoload; dev: PHPUnit, PHPStan, php-cs-fixer
│   ├── Dockerfile †              # PHP 8.3 + Apache + pdo_pgsql + Composer
│   ├── bin/ †
│   │   ├── migrate.php †         # applies migrations/*.sql in order
│   │   └── import-samples.php †  # samples/ as the "Demo samples" project
│   ├── migrations/ †             # 001_init.sql †, 002_..., plain SQL
│   ├── public/ †                 # web root
│   │   ├── index.php †           # single entry point
│   │   └── assets/
│   │       ├── css/app.css
│   │       └── js/ †             # vanilla JS: program.js polls the job status
│   ├── src/ †
│   │   ├── bootstrap.php †       # the real dependencies: PDO, Redis, engine-api
│   │   ├── Application.php †     # constructor wiring and routes
│   │   ├── Http/ †
│   │   │   ├── Router.php †      # method + path → controller
│   │   │   ├── Request.php †
│   │   │   ├── Response.php †    # html() / json() / redirect(), security headers
│   │   │   ├── Kernel.php †      # CSRF check, dispatch, errors to the log
│   │   │   └── Csrf.php †
│   │   ├── Controller/ †         # thin
│   │   ├── Model/ †              # plain readonly classes
│   │   ├── Repository/ †         # PDO, prepared statements only
│   │   └── Service/ †            # logic; EngineClient (engine-api), JobQueue (Redis)
│   ├── templates/ †              # plain PHP views, output escaped with e()
│   └── tests/ †                  # PHPUnit; database tests use a throwaway schema each
│
├── engine/ †                     # Python 3.12
│   ├── pyproject.toml †          # uv, ruff, mypy --strict, pytest
│   ├── Dockerfile †              # the engine-api image
│   ├── poc.py †                  # Phase 1–2 CLI: translate + prove
│   ├── explain.py †              # Phase 2 CLI: explain + rule checks
│   ├── src/engine/
│   │   ├── pipeline.py †         # analyse, reference runs, translate, explain
│   │   ├── api.py †              # FastAPI: /health, /models, /parse
│   │   ├── jobs/ †               # worker.py †, queue.py † (Redis), store.py † (PostgreSQL)
│   │   ├── cobol/
│   │   │   ├── data_division.py †
│   │   │   ├── datatypes.py †    # PIC clause → types
│   │   │   ├── procedure.py †    # paragraphs and their PERFORMs
│   │   │   ├── statements.py †   # statements of a paragraph, nested (no interpretation)
│   │   │   ├── parser.py         # full statement parser (later)
│   │   │   ├── copybooks.py †    # COPY resolution
│   │   │   └── chunker.py        # split to fit the model context
│   │   ├── runtime/
│   │   │   ├── cobol_runtime.py † # helpers the translated Python uses
│   │   │   └── cobol_runtime.php † # the same for PHP (bcmath)
│   │   ├── llm/
│   │   │   ├── ollama_client.py †
│   │   │   ├── prompts.py †      # loader, versions
│   │   │   ├── prompts/ †        # translate_/repair_python.md †, translate_/repair_php.md †, explain.md †
│   │   │   └── cache.py
│   │   ├── explain/
│   │   │   └── explainer.py †    # prompt, schema, rule checks, report
│   │   ├── translate/
│   │   │   ├── python_target.py †
│   │   │   ├── php_target.py †
│   │   │   ├── common.py †       # code extraction, shared errors
│   │   │   ├── repair_loop.py †  # target-neutral repair loop
│   │   │   ├── skeleton.py †     # program layout by rules (+ skeleton_python/php.py †)
│   │   │   ├── paragraph_mode.py † # model writes paragraph bodies into the skeleton
│   │   │   ├── rule_lines.py †   # ACCEPT, SET TO TRUE, PERFORM VARYING written by rules
│   │   │   ├── planner.py †      # expression mode: whole paragraphs by rules, with holes
│   │   │   └── expression_checks.py † # rule checks on the model's answer for a hole
│   │   ├── verify/
│   │   │   ├── sandbox.py †
│   │   │   ├── diff.py †
│   │   │   └── harness.py        # many test cases per program
│   │   └── benchmark/
│   │       ├── runner.py
│   │       └── scoring.py
│   └── tests/ †                  # pytest
│
├── sandboxes/
│   ├── gnucobol/ †               # Dockerfile, run-cobol
│   ├── python/ †
│   └── php/ †                    # PHP 8.3 CLI + bcmath
│
├── samples/ †                    # programs written for this repo
│   ├── 01-payroll/ †             # program.cbl, cases/<NN-name>/{input,expected_output}.txt
│   ├── 02-savings/ †
│   ├── 03-invoice/ †
│   ├── 04-stock/ †               # control break on the item code
│   ├── 05-fxconv/ †              # currency conversion, ROUNDED ties of both signs
│   ├── 06-orders/ †              # record layouts from copybooks/ (COPY)
│   ├── 07-ledger/ †              # variant records through REDEFINES
│   └── 08-loans/ †               # COMP-3 balance and totals
│
└── docs/
    ├── architecture.md †
    ├── type-mapping.md †         # PIC → Python and PHP reference
    ├── prompts.md
    └── benchmark-method.md
```

Each sample has several test cases in `cases/<NN-name>/` (`input.txt` +
`expected_output.txt`). A translation passes only when every case passes.

---

## 5. Core pipeline (target)

```
Upload .cbl (+ copybooks)
   │
   ▼
1. Parse        → divisions, paragraphs, data items, file definitions
2. Resolve      → inline COPY books
3. Chunk        → split by paragraph / section to fit the context window
4. Explain      → LLM: program summary + per-paragraph explanation
5. Map types    → PIC clauses → target types, by rules only (never the LLM)
6. Translate    → rules write the skeleton, LLM writes each paragraph body → full Python / PHP program
7. Verify       → run COBOL + translation on the same test inputs, diff outputs
8. Repair loop  → on mismatch, send the diff back to the LLM (max N attempts)
9. Score        → store the result, show it in the UI
```

A translation counts as done **only** when its equivalence tests pass, never
because of the LLM's own claim. Unsupported constructs fail with a clear
"unsupported construct" error; they are never translated approximately.

### Copybooks

`engine/src/engine/cobol/copybooks.py` pastes each `COPY name.` into the
program before anything else reads it. Copybooks may COPY other copybooks (at
most 8 deep; a loop is refused). Names match without regard to case. A
copybook that cannot be found fails with its name and the line of the COPY.
Every other form (`REPLACING`, `OF` / `IN` a library, a literal name, COPY
among other code on its line) is an unsupported construct.

The rules, the prompts and the explanation checks read the expanded text, and
error messages name the line of the program or of the copybook it came from. A
program without COPY stays byte-identical, so its prompts and hashes do not
change. GnuCOBOL instead compiles the original program with `-I copybooks/`,
so the reference output is that of the real program, not of the expansion.
Translation and explanation records add `copybooks_sha256` (name → SHA-256);
their `cobol_sha256` is of the expanded text.

Where copybooks come from: a sample's `copybooks/` folder (CLI, benchmark,
`make import-samples`), or the copybooks of the program's project in the web
app (table `copybook`). They are uploaded on the project page and are never
replaced, because the programs already stored were checked against them. An
upload's `POST /parse` gets the project's copybooks, so a program that COPYs
a missing copybook is refused before it is stored. The worker writes the
copybooks into `.work/job-<id>/copybooks/`, under the name each COPY spells
(GnuCOBOL looks names up as written).

### Type mapping

Rules, not the LLM. The full table is in `docs/type-mapping.md`.

| COBOL | Python | PHP |
|---|---|---|
| `PIC X(n)` / `A(n)` | `str`, fixed width, padded | `string` (`str_pad`) |
| `PIC 9(n)`, `9(n)V99`, `S9…` | `decimal.Decimal` (integers too) | `string` + `bcmath` |
| Numeric edited (`ZZZ,ZZ9.99`, `-ZZ9`) | `str`, made by `edit()` | `string` |
| `OCCURS n` | `list` | `array` |
| Level 88 | condition on the parent's value | condition on the parent's value |
| `COMP-3` | `decimal.Decimal`, by value only | `string` + `bcmath`, by value only |
| `COMP`, `BINARY` | not supported yet: error | not supported yet: error |
| `REDEFINES` | the same record characters, read another way | the same |

> **Never** use float for money or decimals: `Decimal` in Python, `bcmath` in PHP.

---

## 6. Data model (PostgreSQL, Phase 3)

Built in `app/migrations/001_init.sql`:

```
project        (id, name unique, created_at)
program        (id, project_id, name, source, source_sha256, loc, created_at)
test_case      (id, program_id, name, input bytea,
                expected_output bytea NULL)   -- NULL: GnuCOBOL's output is the reference
job            (id, program_id, kind[explain|translate], target[python|php|NULL],
                status[queued|running|done|failed], error, created/started/finished_at)
explanation    (id, program_id, job_id, model, prompt_version,
                status[passed_checks|failed_checks], summary, paragraphs jsonb,
                problems jsonb, record jsonb)
translation    (id, program_id, job_id, target, mode, model, prompt_name,
                prompt_version, status[passed|failed], attempts, stop_reason,
                code, record jsonb)            -- record = the full translation record
test_run       (id, translation_id, test_case_id, passed, reference bytea,
                actual_output bytea, stderr, diff, duration_ms)
```

Program input and output are stored as bytes.

Benchmark (Phase 4, `002_benchmark.sql`), loaded from `.work/bench-<key>/` by
`make bench-import` (and at the end of `make bench`); loading again replaces
the scores of that benchmark:

```
benchmark_run  (id, bench_key unique, started_at, models jsonb, modes jsonb,
                targets jsonb, sample_set jsonb, runs, status[finished|unfinished],
                translations_expected, config jsonb, imported_at)
benchmark_score(id, benchmark_run_id, model, mode, sample, target, run,
                passed, tests_total, tests_ran, tests_passed, repair_attempts,
                max_attempts, explanation_ok, score, score_runs, score_tests,
                score_repairs, score_explanation, prompt_tokens, output_tokens,
                llm_ms, duration_ms, error, prompts jsonb)
```

A score names its sample (the folder under `samples/`), not a `program` row:
the benchmark reads the samples from disk, not from the app's projects.

Copybooks (Phase 5, `003_copybook.sql`), shared by the programs of a project;
a name is a COBOL word, unique in its project without regard to case:

```
copybook       (id, project_id, name, source, source_sha256, created_at)
```

Schema changes only through plain SQL migrations in `app/migrations/`.

---

## 7. API sketch (Phase 3)

**AI engine (FastAPI, internal)**: built. Slow work goes through the queue, not this API.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | The service is up |
| GET | `/models` | Models Ollama has pulled |
| POST | `/parse` | Can this source be translated? Rules only: `supported`, `error`, program id, paragraphs |
| GET | `/runtime/{target}` | The runtime file translations run with (`cobol_runtime.py` / `.php`), with its SHA-256, for the zip export |
| POST | `/benchmark` | Phase 4 |

**PHP web app (REST, JSON)**: built, except the benchmark endpoints. A POST
needs the session's CSRF token in the `X-CSRF-Token` header. Uploads go through
the HTML form (`POST /projects/{id}/programs`, multipart). `GET
/projects/{id}/export` downloads the project's zip export (see "Zip export").

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/programs/{id}` | The program, its test case names, the latest explanation and the latest translation per target |
| POST | `/api/programs/{id}/jobs` | Queue a job: `{"kind": "explain"}` or `{"kind": "translate", "target": "python"\|"php"}`. 202 with the job; an active job of the same kind and target is given back |
| GET | `/api/programs/{id}/jobs` | The latest 20 jobs, newest first (the page polls this) |
| GET | `/api/jobs/{id}` | One job: `queued`, `running`, `done` or `failed` with `error` |
| GET | `/api/translations/{id}` | Code, status, attempts, stop reason and the test runs of the last attempt |
| GET | `/api/benchmarks` | Every loaded benchmark, newest first |
| GET | `/api/benchmarks/{id}` | The benchmark with its summary per model and mode (score, passes per run, stability) and per sample and target (runs passed); the benchmark page draws its chart from this |
| GET | `/api/ollama` | Ollama status through engine-api `GET /models`: `state` is `connected`, `model-missing` (Ollama is up, `OLLAMA_MODEL` not pulled) or `unavailable` (with `error`); always 200. The header pill of every page asks it after load and every minute while the tab is visible |

No `POST /api/benchmarks`: a benchmark takes hours on the one GPU and runs on
the host (`make bench`), then `make bench-import` loads it. The pages are
`/benchmarks` (the list) and `/benchmarks/{id}` (score table, score chart,
heatmap of runs passed per sample and target).

---

## 8. Benchmark scoring (Phase 4)

Per model × mode × sample × target × run (details: `docs/benchmark-method.md`):

| Metric | Weight |
|---|---|
| Translation compiles / runs | 20% |
| Test cases passed | 50% |
| Repair attempts needed (fewer = better) | 15% |
| Explanation passes the rule checks (complete, no invented names) | 15% |

Also logged, not scored: tokens, duration, model size. These feed a "quality
per second" view.

---

## 9. Roadmap

### Phase 1: CLI proof of concept (Python only), closed on the tooling side
- [x] Docker Compose: `ollama`, sandboxes `gnucobol` and `python`
- [x] Rule-based PIC type mapping and DATA DIVISION reader (moved up from Phase 2)
- [x] Automated equivalence check with a diff (moved up from Phase 2)
- [x] 3 sample programs with input and expected output
- [x] COBOL runtime helpers for translated Python
- [x] Translate with one model, versioned prompt, deterministic settings
- [x] Repair loop with early stop on identical code (moved up from Phase 2)
- [ ] All samples pass with a local model. **Open:** `qwen2.5-coder:3b` passes none.
      With the runtime it gets close (prompt v2: 4 of 5 payroll lines correct),
      but it repeats its code instead of using the repair feedback.

### Phase 2: Verification + PHP target, finished (the model gap stays open)
- [x] Several test cases per program (`cases/`): 19 cases over 5 samples, covering empty input, boundaries, rounding ties of both signs and overflow
- [x] PHP target, `php` sandbox, PHP runtime (`bcmath`)
- [x] Explain step: program and per-paragraph summaries, checked by rules
- [x] 5 sample programs (04-stock: control break, EVALUATE on a field; 05-fxconv: ROUNDED ties, DIVIDE ... ROUNDED, mixed DISPLAY)
- [x] Paragraph mode: rule-generated skeleton, the model writes paragraph bodies, rule checks on each body
- [ ] All samples pass with a local model. **Open:** `qwen2.5-coder:3b` passes 5 of 10 (2026-12-12, three runs; ACCEPT, SET TO TRUE and PERFORM VARYING now written by rules)
      sample/target pairs in paragraph mode, and often returns the same body after a repair

### Phase 3: Service + UI, finished (the model gap stays open)
- [x] FastAPI wrapper around the engine (`/health`, `/models`, `/parse`)
- [x] Custom PHP app: router, request/response, CSRF, PDO repositories, SQL migrations
- [x] Redis job queue: PHP pushes, Python worker consumes, UI polls the status
- [x] Upload a program with test inputs, checked by `/parse`; the reference output comes from GnuCOBOL
- [x] Side-by-side view: COBOL | explanation | Python | PHP
- [x] Test results per translation, with diffs
- [x] `bin/import-samples.php` (`make import-samples`): the 5 samples as the "Demo samples" project, with their hand-checked expected output; safe to run again

### Phase 4: Benchmark, finished (`llama3.2:3b` has one run of three)
- [x] Multi-model runner (`make bench`): models × modes × samples × targets × runs, resumable, results in `.work/bench-<id>/`
- [x] Score table and charts in the UI (`/benchmarks`): table, score bars per model and mode, heatmap of runs passed per sample and target, from PostgreSQL
- [x] Published benchmark results in the README (first benchmark, 2026-12-12; `llama3.2:3b` with one run)

### Phase 5: Polish, finished (the model gap stays open)
- [x] CI on GitHub Actions (`.github/workflows/ci.yml`): `make lint` and `make test` on every push and pull request, against the real images, PostgreSQL and Redis; the benchmark stays manual, since it needs the GPU
- [x] Copybooks: `COPY name.` resolved by rules (nested, case-insensitive), per-project copybooks in the web app (migration 003), sample `06-orders`
- [x] `REDEFINES`: a second view of the same record characters, kept in step by the setters; sample `07-ledger` (variant records, a level-01 group over a group, a group over a number)
- [x] `COMP-3` by value (the same rules as its plain PIC, packed size in the record); DISPLAY, MOVE or ACCEPT of a group holding one, and REDEFINES over one, stay unsupported; sample `08-loans`
- [x] Export a translated project as a zip: the newest passed translation per program and target, with its runtime, the COBOL, copybooks, test cases, `run_tests.sh`, README and manifest (`GET /projects/{id}/export`)

---

## 10. Decisions

| Topic | Decision |
|---|---|
| Web app | Custom PHP 8.3, no framework |
| Translated Python style | Procedural: one function per paragraph, module-level data, `cobol_runtime` helpers |
| Phase 1 samples | Written for this repo (no licence question); `ACCEPT`/`DISPLAY` only |
| Translated PHP style | Procedural, the same as Python: one function per paragraph, `global` data, `cobol_runtime.php` with `bcmath` strings |
| Model | `qwen2.5-coder:3b`; the dev machine has 4 GB of VRAM |
| First benchmark | `qwen2.5-coder:3b`, `qwen2.5-coder:1.5b`, `llama3.2:3b`; paragraph and expression mode; 3 runs; explanation scored by the rule checks |
| UI | Vanilla JS (`fetch()` + polling), no htmx, no build step |
| Job worker | Runs on the host with `uv`, so no container gets the Docker socket; PostgreSQL and Redis published on `127.0.0.1` |
| Test cases of uploads | Inputs only; the reference output is GnuCOBOL's output for the original program |
| Access | No login in Phase 3; everything is published on `127.0.0.1` only |

### Open questions

- File I/O: emulate COBOL fixed-width sequential files, or translate them to CSV/DB?
- Realistic, larger sample programs for the benchmark: source and licence?
- Licence of this repo, and public or private?
