<img width="1348" height="753" alt="image" src="https://github.com/user-attachments/assets/6b3e4cb5-bd29-45f8-910b-b630a6268b24" />

# COBOL Modernization Assistant

> Working name: **cobol-modernizer**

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

**Phase 3 (service + UI) is finished; Phase 4 (benchmark) is next.** The web app at http://127.0.0.1:8080 takes a COBOL program with test
inputs, queues explain and translate jobs for the worker (`make worker`) and
shows COBOL, explanation, Python and PHP side by side with the result of every
test case. `make import-samples` loads the 5 samples as a demo project. `engine/poc.py` translates one sample
program to Python or PHP with a local model. It then runs the original COBOL
(GnuCOBOL) and the translation in isolated sandboxes on every test case of the
sample and reports ✅ or a diff, repairing failed translations a few times.
By default rules generate the whole program skeleton and the model writes only
the paragraph bodies; with `qwen2.5-coder:3b` that passes 4 of 10
sample/target pairs so far (the whole-program mode passes none). `engine/explain.py` writes a
plain-language explanation per program and per paragraph and checks it by rules
(complete, no invented names); its content is a draft, not verified.

## Quick start

Requirements: Docker, `make`, [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env
make build         # build the sandbox images and the app image
make up            # start Ollama, PostgreSQL, Redis and the web app
make pull-model    # qwen2.5-coder:3b by default (OLLAMA_MODEL in .env)
make app-install   # PHP dependencies (Composer runs in the app container)
make migrate       # create the database tables
make import-samples  # the 5 samples as the "Demo samples" project (safe to run again)
make worker        # in its own terminal: runs the jobs the web app queues
# web app: http://127.0.0.1:8080

make poc SAMPLE=01-payroll              # Python target
make poc SAMPLE=01-payroll TARGET=php
make poc-all TARGET=php                 # every sample in samples/
make explain SAMPLE=03-invoice          # .work/03-invoice/explain/explanation.md

make test          # pytest + PHPUnit
make lint          # ruff + mypy --strict, php-cs-fixer + PHPStan level 8
```

Each run writes the translation and a JSON record (model, prompt version, seed,
result) to `.work/<sample>/<target>/`.

## Repository

| Path | What |
|---|---|
| `app/` | PHP 8.3 web app, no framework: router, CSRF, PDO repositories, SQL migrations, plain PHP templates |
| `engine/` | Python engine (pipeline, job worker, internal FastAPI): COBOL reader, PIC type rules, runtime helpers, prompts, Ollama client, sandbox runner |
| `sandboxes/` | Docker images that run COBOL and generated code with no network and a read-only file system |
| `samples/` | Sample COBOL programs with input and expected output |
| `docs/architecture.md` | Design, roadmap, decisions |
| `docs/type-mapping.md` | How COBOL `PIC` clauses map to Python types |
| `CLAUDE.md` | Rules and conventions for working in this repo |
