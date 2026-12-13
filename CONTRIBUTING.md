# Contributing to Lazarus

Thanks for your interest! Bug reports, new sample programs, support for more
COBOL constructs and benchmark results on other hardware are all welcome.

## Before you start

- For anything bigger than a small fix, **open an issue first** and describe
  the plan in a few lines, so we can agree on the approach before you write
  the code.
- Read [docs/architecture.md](docs/architecture.md) before a change that
  touches the architecture, and [docs/type-mapping.md](docs/type-mapping.md)
  before one that touches data types.

## Setup

Requirements: Docker, `make` and [uv](https://docs.astral.sh/uv/). An NVIDIA
GPU makes the model much faster, but tests never call a model.

```bash
cp .env.example .env
make build && make up && make app-install && make migrate
make lint   # ruff + mypy --strict, php-cs-fixer + PHPStan level 8
make test   # pytest + PHPUnit
```

PHP tools run inside the `app` container and Python runs through
`uv run --project engine ...`, so you need neither PHP nor Python on the host.

## Rules that every change keeps

These are what make a translation trustworthy, so pull requests that break
them cannot be merged:

- **No floats for money or decimals.** Use `decimal.Decimal` in Python and
  `bcmath` strings in PHP.
- **Types come from rules, never from the model.** `PIC` clauses go through
  `engine/src/engine/cobol/datatypes.py`.
- **A translation counts as correct only when its equivalence tests pass**:
  every test case prints exactly what GnuCOBOL prints.
- **Generated code runs only inside the sandbox containers**, never on the
  host.
- **Prompts are versioned files** in `engine/src/engine/llm/prompts/`. Change a
  prompt by editing its file and bumping its version.
- **Outputs are deterministic**: temperature 0 and a fixed seed.
- **Unsupported COBOL fails with a clear "unsupported construct" error.** It
  is never translated into something approximate.
- **Never edit an `expected_output.txt` to make a test pass.** If one looks
  wrong, say so in an issue.

## Code style

- **Python** (`engine/`): Python 3.12, full type hints, `mypy --strict`, `ruff`,
  `pytest`; `httpx` for HTTP, no LLM frameworks.
- **PHP** (`app/`): PHP 8.3 with no framework, `declare(strict_types=1)`, PSR-12,
  PDO with prepared statements only, every output escaped through `e()`.
  Ask in an issue before adding a Composer package.
- **Frontend**: vanilla HTML, CSS and JS, with no build step and no framework.
- Comments and docs are in English.

## Adding a sample program

Each sample lives in `samples/NN-name/` with `program.cbl` and one or more test
cases in `cases/<case>/` (`input.txt`, `expected_output.txt`). The expected
output is what GnuCOBOL prints, checked by hand against an independent
calculation. Cover the edge cases: empty input, boundaries, rounding ties
(negative too) and field overflow. Only add programs you wrote yourself or
that have a licence compatible with MIT, and say which in the pull request.

## Pull requests

- Keep commits small and focused, in conventional style: `feat:`, `fix:`,
  `test:`, `docs:`.
- Add or extend tests with the code, not afterwards.
- Run `make lint` and `make test` before you open the pull request. CI runs
  both on every push.
- Never commit secrets: settings live in `.env`, which git ignores. Keep
  `.env.example` up to date when you add a setting.

By contributing, you agree that your contribution is licensed under the
[MIT License](LICENSE) of this project, and that you follow the
[Code of Conduct](CODE_OF_CONDUCT.md).
