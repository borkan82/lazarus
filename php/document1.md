# COBOL Modernization Assistant — Structure Draft

> Working name: **cobol-modernizer**
> Status: draft v0.1

## 1. Goal

A self-hosted tool that takes legacy COBOL programs and:

1. **Explains** them in plain language (per program, per paragraph, per data structure)
2. **Translates** them into **Python** and **PHP**
3. **Proves** the translation with automated equivalence tests (same input → same output)
4. **Benchmarks** local LLMs (via Ollama) on how well they understand and translate COBOL

Everything runs locally: no code leaves the machine. This matters because real COBOL is usually confidential business logic.

---

## 2. High-level architecture

```
                 ┌──────────────────────────────┐
  Browser / CI ─▶│  PHP — Symfony app (web/API) │
                 │  UI, projects, jobs, results │
                 └──────────────┬───────────────┘
                                │ Messenger (Redis transport)
                                ▼
                 ┌──────────────────────────────┐
                 │  Python — FastAPI AI engine  │
                 │  parse · explain · translate │
                 │  · test · score              │
                 └───┬──────────────┬───────────┘
                     │              │
                     ▼              ▼
               ┌──────────┐   ┌──────────────────────┐
               │  Ollama  │   │  Sandboxes (Docker)  │
               │  models  │   │  gnucobol · python · │
               └──────────┘   │  php — run & compare │
                              └──────────────────────┘

   Shared: PostgreSQL (data) · Redis (queue, cache)
```

### Responsibility split

| Layer | Language | Responsibility |
|---|---|---|
| Web app & API | PHP 8.3 / Symfony 7 | UI, auth, projects, upload, job orchestration, results, REST API |
| AI engine | Python 3.12 / FastAPI | COBOL parsing, chunking, prompting, translation, scoring |
| LLM runtime | Ollama | Local models (e.g. Qwen Coder, DeepSeek Coder, Llama, Mistral) |
| Execution sandboxes | Docker | Run original COBOL and generated Python/PHP in isolation |
| Storage | PostgreSQL | Programs, translations, test cases, runs, scores |
| Queue / cache | Redis | Messenger transport, prompt/result cache |

---

## 3. Repository structure

```
cobol-modernizer/
├── README.md
├── docker-compose.yml
├── .env.example
├── .gitlab-ci.yml
├── Makefile                      # make up, make test, make bench
│
├── app/                          # PHP — Symfony
│   ├── composer.json
│   ├── config/
│   ├── migrations/
│   ├── src/
│   │   ├── Controller/
│   │   │   ├── ProjectController.php
│   │   │   ├── ProgramController.php
│   │   │   ├── TranslationController.php
│   │   │   └── BenchmarkController.php
│   │   ├── Entity/
│   │   │   ├── Project.php
│   │   │   ├── Program.php
│   │   │   ├── Copybook.php
│   │   │   ├── Translation.php
│   │   │   ├── TestCase.php
│   │   │   ├── TestRun.php
│   │   │   └── BenchmarkRun.php
│   │   ├── Message/              # async jobs
│   │   │   ├── AnalyzeProgram.php
│   │   │   ├── TranslateProgram.php
│   │   │   └── RunBenchmark.php
│   │   ├── MessageHandler/
│   │   ├── Service/
│   │   │   └── AiEngineClient.php    # HTTP client → FastAPI
│   │   └── Repository/
│   ├── templates/                # Twig: upload, side-by-side diff, scores
│   └── tests/                    # PHPUnit
│
├── engine/                       # Python — FastAPI
│   ├── pyproject.toml
│   ├── src/engine/
│   │   ├── main.py               # FastAPI entrypoint
│   │   ├── api/
│   │   │   ├── analyze.py
│   │   │   ├── translate.py
│   │   │   ├── verify.py
│   │   │   └── benchmark.py
│   │   ├── cobol/
│   │   │   ├── parser.py         # divisions, sections, paragraphs
│   │   │   ├── copybooks.py      # COPY resolution
│   │   │   ├── datatypes.py      # PIC clause → Python/PHP types
│   │   │   └── chunker.py        # split to fit model context
│   │   ├── llm/
│   │   │   ├── ollama_client.py
│   │   │   ├── prompts/          # versioned prompt templates
│   │   │   │   ├── explain.md
│   │   │   │   ├── translate_python.md
│   │   │   │   └── translate_php.md
│   │   │   └── cache.py
│   │   ├── translate/
│   │   │   ├── python_target.py
│   │   │   ├── php_target.py
│   │   │   └── assembler.py      # stitch chunks into one program
│   │   ├── verify/
│   │   │   ├── sandbox.py        # run code in Docker containers
│   │   │   ├── harness.py        # same input → compare outputs
│   │   │   └── diff.py
│   │   └── benchmark/
│   │       ├── runner.py
│   │       └── scoring.py
│   └── tests/                    # pytest
│
├── sandboxes/
│   ├── gnucobol/Dockerfile
│   ├── python/Dockerfile
│   └── php/Dockerfile
│
├── samples/                      # benchmark corpus
│   ├── 01-hello/
│   │   ├── program.cbl
│   │   └── cases/                # input files + expected output
│   ├── 02-payroll/
│   ├── 03-file-io-sequential/
│   ├── 04-packed-decimal/
│   └── 05-report-writer/
│
└── docs/
    ├── architecture.md
    ├── type-mapping.md           # PIC → Python / PHP reference
    ├── prompts.md
    └── benchmark-method.md
```

---

## 4. Core pipeline

```
Upload .cbl (+ copybooks)
   │
   ▼
1. Parse        → divisions, paragraphs, data items, file definitions
2. Resolve      → inline COPY books
3. Chunk        → split by paragraph / section to fit the context window
4. Explain      → LLM: program summary + per-paragraph explanation
5. Map types    → PIC clauses → target types (rule-based first, LLM second)
6. Translate    → LLM per chunk → assemble into a full Python / PHP program
7. Verify       → run COBOL + translation on the same test inputs, diff outputs
8. Repair loop  → on mismatch, send the diff back to the LLM (max N attempts)
9. Score        → store result, show it in the UI
```

### Type mapping (start rule-based, not LLM)

| COBOL | Python | PHP |
|---|---|---|
| `PIC X(n)` | `str` (fixed width, padded) | `string` (str_pad) |
| `PIC 9(n)` | `int` | `int` |
| `PIC 9(n)V99` | `decimal.Decimal` | `string` + `bcmath` |
| `PIC S9(n) COMP-3` | `Decimal` (packed decode) | `string` + `bcmath` |
| `OCCURS n TIMES` | `list` | `array` |
| `REDEFINES` | `memoryview` / struct helper | `pack` / `unpack` helper |
| Level 88 | `bool` property / `Enum` | `enum` / const |

> Rule: **never** use float for money. Decimal in Python, bcmath in PHP.

---

## 5. Data model (PostgreSQL)

```
project        (id, name, created_at)
program        (id, project_id, name, source, loc, parsed_ast jsonb)
copybook       (id, project_id, name, source)
translation    (id, program_id, target[python|php], model, prompt_version,
                code, status, attempts, created_at)
explanation    (id, program_id, model, summary, per_paragraph jsonb)
test_case      (id, program_id, name, input_files jsonb, expected_output)
test_run       (id, translation_id, test_case_id, passed bool,
                actual_output, diff, duration_ms)
benchmark_run  (id, started_at, models jsonb, sample_set, status)
benchmark_score(id, benchmark_run_id, model, program_id, target,
                compiles bool, tests_passed int, tests_total int,
                repair_attempts int, tokens int, duration_ms)
```

---

## 6. API sketch

**AI engine (FastAPI, internal)**

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/analyze` | Parse + explain a program |
| POST | `/translate` | Translate to `python` or `php` |
| POST | `/verify` | Run equivalence tests |
| POST | `/benchmark` | Run models × samples × targets |
| GET | `/models` | List available Ollama models |

**Symfony app (public REST)**

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/projects/{id}/programs` | Upload COBOL |
| POST | `/api/programs/{id}/translate` | Queue a translation job |
| GET | `/api/translations/{id}` | Status, code, test results |
| POST | `/api/benchmarks` | Start a benchmark run |
| GET | `/api/benchmarks/{id}` | Score table |

---

## 7. Benchmark scoring

Per model × program × target:

| Metric | Weight |
|---|---|
| Translation compiles / runs | 20% |
| Test cases passed | 50% |
| Repair attempts needed (fewer = better) | 15% |
| Explanation quality (rubric or LLM-as-judge) | 15% |

Also logged, not scored: tokens, duration, model size. These feed a "quality per second" view.

---

## 8. Roadmap

### Phase 1: CLI proof of concept (Python only)
- [ ] Docker Compose: `ollama`, `gnucobol`
- [ ] Minimal COBOL parser (divisions + paragraphs)
- [ ] Explain + translate one program to Python with one model
- [ ] Run both, compare output manually

### Phase 2: Verification + PHP target
- [ ] Equivalence harness (automated diff)
- [ ] Repair loop
- [ ] PHP target + `php` sandbox
- [ ] Rule-based PIC type mapping
- [ ] 5 sample programs with test cases

### Phase 3: Service + UI
- [ ] FastAPI wrapper around the engine
- [ ] Symfony app, entities, migrations
- [ ] Messenger async jobs → engine
- [ ] Side-by-side view: COBOL | explanation | Python | PHP
- [ ] Test results per translation

### Phase 4: Benchmark
- [ ] Multi-model runner
- [ ] Score table + charts in UI
- [ ] Published benchmark results in README

### Phase 5: Polish
- [ ] GitLab CI: lint, PHPUnit, pytest, nightly benchmark
- [ ] Copybook support, `REDEFINES`, `COMP-3`
- [ ] Export translated project as a zip

---

## 9. Open questions

- Which Ollama models to include in the first benchmark? (size limit depends on local GPU/RAM)
- Python output style: plain procedural, or idiomatic (dataclasses, classes per section)?
- PHP output: plain scripts or Symfony-style service classes?
- File I/O: emulate COBOL fixed-width sequential files, or translate them to CSV/DB?
- Where to get realistic sample programs? (own GnuCOBOL exercises, public repos, IBM samples)
- Licence and public or private repo?
