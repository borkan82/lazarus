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

**Phase 2: verification + PHP target.** `engine/poc.py` translates one sample
program to Python or PHP with a local model. It then runs the original COBOL
(GnuCOBOL) and the translation in isolated sandboxes on every test case of the
sample and reports ✅ or a diff, repairing failed translations a few times.
No sample passes with `qwen2.5-coder:3b` yet.

## Quick start

Requirements: Docker, `make`, [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env
make up            # start Ollama
make build         # build the sandbox images
make pull-model    # qwen2.5-coder:3b by default (OLLAMA_MODEL in .env)

make poc SAMPLE=01-payroll              # Python target
make poc SAMPLE=01-payroll TARGET=php
make poc-all TARGET=php                 # every sample in samples/

make test          # pytest
make lint          # ruff + mypy --strict
```

Each run writes the translation and a JSON record (model, prompt version, seed,
result) to `.work/<sample>/<target>/`.

## Repository

| Path | What |
|---|---|
| `engine/` | Python engine: COBOL reader, PIC type rules, runtime helpers, prompts, Ollama client, sandbox runner |
| `sandboxes/` | Docker images that run COBOL and generated code with no network and a read-only file system |
| `samples/` | Sample COBOL programs with input and expected output |
| `docs/architecture.md` | Design, roadmap, decisions |
| `docs/type-mapping.md` | How COBOL `PIC` clauses map to Python types |
| `CLAUDE.md` | Rules and conventions for working in this repo |
