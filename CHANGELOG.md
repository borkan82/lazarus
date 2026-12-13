# Changelog

All notable changes to Lazarus are listed here. Versions follow
[Semantic Versioning](https://semver.org/): a breaking change to the `.env`
settings, the `make` commands, the JSON API or the database migrations means a
new major version.

## v1.0.0 (2026-12-13)

The first public release. Lazarus explains legacy COBOL in plain language,
translates it to Python and PHP with a local model, and **proves every
translation**: the original program runs in GnuCOBOL and the translation runs
in a sandbox on the same test inputs, and a translation counts as passed only
when every test case prints exactly what COBOL prints. Everything runs on your
own machine; no code is sent to an outside service.

### Features

- **Web app** at `http://127.0.0.1:8080`: organise programs in projects, upload
  a `.cbl` with its test inputs, queue explain and translate jobs, and see COBOL,
  explanation, Python and PHP side by side with a diff for every failed test
  case. The header shows whether Ollama is up and has the model.
- **Translation to Python and PHP**, procedural and readable: one function per
  COBOL paragraph, `decimal.Decimal` in Python and `bcmath` strings in PHP. No
  floating point touches money or decimals.
- **Rules first, model second.** Data types, initial values, records, level-88
  conditions and program flow are written by rules from the `PIC` clauses. In
  the default *expression mode* the model only translates the `COMPUTE`
  expressions and conditions that rules cannot write, and every answer is
  checked before it is used. A failed translation is repaired up to a set
  number of attempts.
- **Explanations** per program and per paragraph, checked by rules: every
  paragraph is explained and no invented names appear.
- **COBOL coverage**: `ACCEPT`/`DISPLAY` programs with `MOVE`, arithmetic
  (`ROUNDED`, truncation, field overflow as GnuCOBOL does it), `IF`/`EVALUATE`,
  `PERFORM` (including `VARYING` and `UNTIL`), level-88 conditions, edited
  pictures, copybooks (`COPY name.`), `REDEFINES` and `COMP-3` values.
- **Zip export** of a project: every translation that passed, with its runtime,
  the original COBOL, the copybooks, the test cases and a `run_tests.sh` that
  proves it again anywhere.
- **Benchmark** of local models (`make bench`), with a score table, chart and
  pass heatmap at `/benchmarks`.
- **8 sample programs** with hand-checked expected output, covering rounding
  ties, boundaries, empty input and field overflow.
- **CI** on GitHub Actions: lint (ruff, mypy `--strict`, php-cs-fixer, PHPStan
  level 8) and about 670 tests on every push.

### Results

With `qwen2.5-coder:3b` on a 4 GB GPU, temperature 0, three runs on the first 5
samples and both targets:

| Mode | Sample/target pairs passed |
|---|---|
| expressions (default) | **9 of 10**, every run |
| paragraphs (the model writes every paragraph body) | 5 of 10, every run |
| program (the model writes the whole program) | 0 of 10 |

Full results for three models, and the scoring method, are in the
[README](README.md#benchmark-results) and
[docs/benchmark-method.md](docs/benchmark-method.md).

### Known limitations

- **Not every translation passes.** In expression mode, 05-fxconv to Python
  fails: the model copies an example constant from its prompt. Lazarus reports
  that failure; it never marks a translation as passed unless its tests pass.
- **Only `ACCEPT` and `DISPLAY` for input and output.** Programs that read or
  write files are refused for now.
- **Unsupported constructs are refused with a clear message**, never
  translated approximately: every `USAGE` other than `DISPLAY` and `COMP-3`
  (such as `COMP` and `BINARY`), `PICTURE` scaling with `P`, floating insertion
  in edited pictures, `RENAMES`, the report writer, `COPY ... REPLACING`, and
  `REDEFINES` that is larger than its target or has `VALUE` or `OCCURS`.
  `COMP-3` is supported by value only: not inside a group that is moved,
  displayed or accepted as a whole, and not under a `REDEFINES`.
- **Small local models.** Results were measured with 1.5B to 3B models on 4 GB
  of VRAM. `llama3.2:3b` does not fit and was too slow to finish more than one
  run. Ollama is not fully deterministic across runs even at temperature 0, so
  judge a change on several runs.
- **No login.** The app is built for one machine and publishes every port on
  `127.0.0.1` only. Do not expose it to a network.

### Requirements

Docker, `make` and [uv](https://docs.astral.sh/uv/). An NVIDIA GPU with 4 GB of
VRAM is recommended; without one Ollama runs on the CPU, slowly. Models are
downloaded through Ollama and each has its own licence: see
[Models](README.md#models).

### Getting started

```bash
cp .env.example .env
make build && make up && make pull-model
make app-install && make migrate && make import-samples
make worker   # in its own terminal
```

Then open `http://127.0.0.1:8080`. The [README](README.md#quick-start) has the
details.
