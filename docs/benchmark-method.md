# Benchmark method

How `make bench` (`engine/bench.py`, `engine/src/engine/benchmark/`) measures
local models on COBOL understanding and translation.

## What runs

For every **model**, **run** and **sample**:

1. The model explains the program once (`explain_program` prompt). The
   explanation is checked by rules: valid JSON, every paragraph explained
   exactly once, no empty summaries, no names that are not in the program.
2. The model translates the program in every **mode** to every **target**
   (Python, PHP), through the same pipeline as `make poc`: the same prompts,
   the same repair loop (up to `MAX_ATTEMPTS` translations, early stops
   included) and the same equivalence tests in the sandboxes.

The original COBOL runs once per sample before any model, and must still
print each case's hand-checked `expected_output.txt`.

First benchmark (2026-12-12): `qwen2.5-coder:3b`, `qwen2.5-coder:1.5b` and
`llama3.2:3b`; paragraph and expression mode; the 5 samples; both targets;
3 runs. That is 3 × 2 × 5 × 2 × 3 = 180 translations and 45 explanations.
Every call uses temperature 0 and seed 42. Ollama is still not fully
deterministic across runs, so each cell is repeated and the table shows how
many runs passed.

## Modes

- **paragraphs**: rules write the program skeleton, and the model writes every
  paragraph body. This measures COBOL translation by the model.
- **expressions**: rules write whole paragraphs, and the model only translates
  COMPUTE expressions and conditions that rules cannot write. This measures
  the default pipeline, but very little of the model: a sample with no such
  hole (04-stock) passes without a model call, for every model.
- **program** (not in the first run): the model writes the whole program.

## Score per translation

| Part | Weight | Measured as |
|---|---|---|
| Runs | 20 % | the share of cases where the final code ran without a crash or a timeout (0 when there was no usable code) |
| Tests | 50 % | the share of cases whose output equals the COBOL output byte for byte |
| Repairs | 15 % | 1 when the first attempt passed, falling linearly to 0 at the last allowed attempt; 0 when it never passed |
| Explanation | 15 % | 1 when that model's explanation of the sample, in the same run, passed the rule checks, else 0 |

The score is 0 to 100. It ranks models. It never makes a failed translation
partly correct: a translation counts as correct only when every case passes.
An explanation that passes the rule checks is complete, not proven correct.

Logged but not scored: prompt and output tokens, model time, wall time
(sandbox runs included), model size on disk, prompt versions and the git
commit.

## Output

`.work/bench-<id>/`:

- `config.json`: models, modes, samples, targets, runs, seed, attempts, model
  sizes, git commit
- `results.jsonl`: one line per explanation and per translation, appended when
  it finishes, with the score and its parts. Give the same `--id`
  (`make bench BENCH_ID=...`) to resume a benchmark that stopped. Finished
  translations are skipped, and a resume with other settings is refused.
- `summary.md`: per model and mode, the mean score, the passed count, the
  passes per run (and whether they were the same in every run), the
  explanation pass rate, mean output tokens and seconds. Then the runs passed
  per sample and target.

Each translation keeps its files (attempts, model replies,
`translation.json`) in `.work/b<id>-<model>-<sample>-<mode>-r<run>/`.

`make bench` loads the results into PostgreSQL at the end (`benchmark_run`,
`benchmark_score`, see `app/migrations/002_benchmark.sql`); when the database
is down it only warns. `make bench-import BENCH_ID=...` loads a benchmark
again (after a resume, say) and replaces its scores. `make bench-summary
BENCH_ID=...` writes `summary.md` of a stopped benchmark.
