<p align="center"><img src="app/public/assets/img/lazarus-mark.png" width="96" height="96" alt="Lazarus logo"></p>

<h1 align="center">Lazarus</h1>
<p align="center"><b>COBOL modernization assistant</b>: explain, translate, prove.</p>

<p align="center">
  <a href="https://github.com/borkan82/lazarus/actions/workflows/ci.yml"><img src="https://github.com/borkan82/lazarus/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT License"></a>
</p>

![The project page: programs with their translation status, and the upload forms](docs/images/project-page.png)

A self-hosted tool that takes legacy COBOL programs and:

1. **Explains** them in plain language
2. **Translates** them into **Python** and **PHP**
3. **Proves** each translation with equivalence tests: the same input must give the same output as the original COBOL
4. **Benchmarks** local LLMs (via Ollama) on COBOL understanding and translation

Everything runs locally: no code leaves the machine. Real COBOL is usually
confidential business logic.

The target system is a custom PHP 8.3 web app (no framework) that queues jobs in
Redis for a Python 3.12 engine. The engine uses Ollama and runs code in Docker
sandboxes, and the results are stored in PostgreSQL. See
[docs/architecture.md](docs/architecture.md).

## Status

**Phase 5 (polish) is finished**, and with it the roadmap: CI runs on every
push; copybooks, `REDEFINES` and `COMP-3` are supported; a project exports as a
zip of its proven translations. The multi-model benchmark (Phase 4), its
storage and its pages are done, and the first results are below.

The web app at http://127.0.0.1:8080 takes a COBOL program with test inputs,
queues explain and translate jobs for the worker (`make worker`) and shows
COBOL, explanation, Python and PHP side by side with the result of every test
case. Copybooks are uploaded per project, and programs COPY them by name. A
project downloads as a zip with every translation that passed its tests, next
to its runtime, the original COBOL, the test cases and a `run_tests.sh` that
checks them again.
`make import-samples` loads the samples (with their copybooks) as a demo project, and
`/benchmarks` shows the benchmark results.

`engine/poc.py` translates one sample program to Python or PHP with a local
model. It runs the original COBOL (GnuCOBOL) and the translation in isolated
sandboxes on every test case of the sample and reports ✅ or a diff, repairing
failed translations a few times. A translation counts as correct only when
every case prints exactly what COBOL prints. There are three modes:

- **expressions** (default): rules write each paragraph, and the model only
  translates the COMPUTE expressions and conditions that rules cannot write.
  With `qwen2.5-coder:3b` this passes 9 of 10 sample/target pairs.
- **paragraphs**: rules write the program skeleton, and the model writes every
  paragraph body: 5 of 10.
- **program**: the model writes the whole program: none pass.

`engine/explain.py` writes a plain-language explanation per program and per
paragraph and checks it by rules (complete, no invented names); its content is
a draft, not verified.

## Benchmark results

![The benchmark page: score per model and mode, and runs passed per sample and target](docs/images/benchmark-page.png)

First benchmark, 2026-12-12: three local models on the 5 samples (19 test
cases), both targets, temperature 0, seed 42, up to 3 attempts per
translation, on a GTX 1650 Ti with 4 GB of VRAM. Method and scoring:
[docs/benchmark-method.md](docs/benchmark-method.md).

| Model | Mode | Score | Pairs passed per run | Seconds per translation |
|---|---|---:|---|---:|
| `qwen2.5-coder:3b` | expressions | **90.8** | 9 · 9 · 9 of 10 | 5 |
| `qwen2.5-coder:3b` | paragraphs | 63.0 | 5 · 5 · 5 of 10 | 35 |
| `qwen2.5-coder:1.5b` | expressions | 73.0 | 7 · 7 · 7 of 10 | 4 |
| `qwen2.5-coder:1.5b` | paragraphs | 23.0 | 0 · 0 · 0 of 10 | 24 |
| `llama3.2:3b` ¹ | expressions | 52.8 | 3 of 10 (one run) | 21 |
| `llama3.2:3b` ¹ | paragraphs | 28.8 | 1 of 10 (one run) | 323 |

Score: 0 to 100, the mean over every sample, target and run: the code runs
(20 %), the tests pass (50 %), few repairs were needed (15 %), the explanation
passes the rule checks (15 %). The score ranks models; only a pair that passes
every test case counts as translated.

- **`qwen2.5-coder:3b` is the best model in both modes**, and every one of its
  runs passed the same pairs. The one pair it fails in expression mode,
  05-fxconv Python, copies the example constant from the prompt.
- **Paragraph mode measures the model; expression mode measures the
  pipeline.** In expression mode a model only answers a few small questions,
  and 04-stock needs no model call at all, so it passes for every model.
- **`qwen2.5-coder:1.5b` cannot write paragraph bodies** (0 of 30). In
  expression mode it passes all of Python but only 2 PHP pairs.
- **The explanation check does not separate the models:** every explanation
  from all three passed it.
- ¹ **`llama3.2:3b` has one run.** It does not fit in 4 GB of VRAM, and
  Ollama's process for it grew in RAM with every new prompt until the kernel
  killed it. Unloading the model after every request fixed that but made it
  too slow to finish: the benchmark was stopped after run 1 (and 2 pairs of
  run 2, which `/benchmarks` also shows). Two of its three expression-mode
  passes are 04-stock.

## Quick start

Requirements: Docker, `make`, [uv](https://docs.astral.sh/uv/). An NVIDIA GPU
with 4 GB of VRAM runs `qwen2.5-coder:3b` comfortably; without one, Ollama runs
on the CPU, slowly.

```bash
cp .env.example .env
make build         # build the sandbox images and the app image
make up            # start Ollama, PostgreSQL, Redis and the web app
make pull-model    # qwen2.5-coder:3b by default (OLLAMA_MODEL in .env)
make app-install   # PHP dependencies (Composer runs in the app container)
make migrate       # create the database tables
make import-samples  # the samples as the "Demo samples" project (safe to run again)
make worker        # in its own terminal: runs the jobs the web app queues
# web app: http://127.0.0.1:8080

make poc SAMPLE=01-payroll              # Python target
make poc SAMPLE=01-payroll TARGET=php
make poc-all TARGET=php                 # every sample in samples/
make explain SAMPLE=03-invoice          # .work/03-invoice/explain/explanation.md

make bench         # benchmark the models (BENCH_MODELS in the Makefile); takes hours
make bench-summary BENCH_ID=...   # summary.md of a stopped benchmark
make bench-import BENCH_ID=...    # load a benchmark into PostgreSQL for /benchmarks

make test          # pytest + PHPUnit
make lint          # ruff + mypy --strict, php-cs-fixer + PHPStan level 8
make help          # every make target with its description
```

CI (GitHub Actions) runs `make lint` and `make test` on every push and pull
request; the benchmark is not part of it, since it needs the GPU.

Each run writes the translation and a JSON record (model, prompt version, seed,
result) to `.work/<sample>/<target>/`. A benchmark writes `.work/bench-<id>/`
(`config.json`, `results.jsonl`, `summary.md`).

## Repository

| Path | What |
|---|---|
| `app/` | PHP 8.3 web app, no framework: router, CSRF, PDO repositories, SQL migrations, plain PHP templates |
| `engine/` | Python engine (pipeline, job worker, internal FastAPI): COBOL reader, PIC type rules, runtime helpers, prompts, Ollama client, sandbox runner |
| `sandboxes/` | Docker images that run COBOL and generated code with no network and a read-only file system |
| `samples/` | Sample COBOL programs with input and expected output |
| `docs/architecture.md` | Design, roadmap, decisions |
| `docs/benchmark-method.md` | How the benchmark runs and scores |
| `docs/type-mapping.md` | How COBOL `PIC` clauses map to Python types |
| `CLAUDE.md` | Rules and conventions for working in this repo |

## Models

Lazarus does not ship any model. `make pull-model` downloads one through
Ollama, and every model comes with its own licence, which you accept when you
pull it. Read it before you use a model, especially for commercial work:
the licences of the Qwen2.5-Coder and Llama 3.2 models used in the benchmark
differ by model and size. Their terms are on each model's page in the
[Ollama library](https://ollama.com/library).

## Contributing

Contributions are welcome: read [CONTRIBUTING.md](CONTRIBUTING.md) first. This
project follows a [Code of Conduct](CODE_OF_CONDUCT.md). To report a security
problem, see [SECURITY.md](SECURITY.md); please do not open a public issue for
one.

## License

[MIT](LICENSE). The sample programs in `samples/` were written for this
repository and are under the same licence.
