-- 002: expression mode for translations; the benchmark tables (Phase 4).
--
-- Expression mode (the default since 2026-12-12) was missing from the mode
-- check, so the worker could not store a translation made in that mode.

ALTER TABLE translation DROP CONSTRAINT translation_mode_check;
ALTER TABLE translation ADD CONSTRAINT translation_mode_check
    CHECK (mode IN ('paragraphs', 'expressions', 'program'));

-- One benchmark (engine/bench.py), loaded from .work/bench-<key>/ by
-- `make bench-import`. Loading it again replaces its scores.
CREATE TABLE benchmark_run (
    id                     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    bench_key              text NOT NULL UNIQUE
                           CHECK (bench_key ~ '^[A-Za-z0-9][A-Za-z0-9_-]*$'),
    started_at             timestamptz,  -- NULL for a benchmark that did not record it
    models                 jsonb NOT NULL,  -- ["qwen2.5-coder:3b", ...]
    modes                  jsonb NOT NULL,
    targets                jsonb NOT NULL,
    sample_set             jsonb NOT NULL,  -- sample names under samples/
    runs                   integer NOT NULL CHECK (runs >= 1),
    -- unfinished: stopped before every translation was done
    status                 text NOT NULL CHECK (status IN ('finished', 'unfinished')),
    translations_expected  integer NOT NULL CHECK (translations_expected >= 0),
    config                 jsonb NOT NULL,  -- config.json as written by the runner
    imported_at            timestamptz NOT NULL DEFAULT now()
);

-- One translation of one sample by one model, in one mode, to one target, in
-- one run, scored as in docs/benchmark-method.md. The sample is its name under
-- samples/, not a program row: the benchmark reads the samples from disk.
CREATE TABLE benchmark_score (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    benchmark_run_id   bigint NOT NULL REFERENCES benchmark_run (id) ON DELETE CASCADE,
    model              text NOT NULL,
    mode               text NOT NULL CHECK (mode IN ('paragraphs', 'expressions', 'program')),
    sample             text NOT NULL,
    target             text NOT NULL CHECK (target IN ('python', 'php')),
    run                integer NOT NULL CHECK (run >= 1),
    -- passed only when every test case gave the COBOL output
    passed             boolean NOT NULL,
    tests_total        integer NOT NULL CHECK (tests_total >= 0),
    tests_ran          integer NOT NULL CHECK (tests_ran BETWEEN 0 AND tests_total),
    tests_passed       integer NOT NULL CHECK (tests_passed BETWEEN 0 AND tests_total),
    repair_attempts    integer NOT NULL CHECK (repair_attempts >= 0),  -- translations made
    max_attempts       integer NOT NULL CHECK (max_attempts >= 1),
    explanation_ok     boolean NOT NULL,  -- passed the rule checks; never "correct"
    score              numeric(5, 2) NOT NULL CHECK (score BETWEEN 0 AND 100),
    score_runs         numeric(4, 3) NOT NULL CHECK (score_runs BETWEEN 0 AND 1),
    score_tests        numeric(4, 3) NOT NULL CHECK (score_tests BETWEEN 0 AND 1),
    score_repairs      numeric(4, 3) NOT NULL CHECK (score_repairs BETWEEN 0 AND 1),
    score_explanation  numeric(4, 3) NOT NULL CHECK (score_explanation BETWEEN 0 AND 1),
    prompt_tokens      integer NOT NULL CHECK (prompt_tokens >= 0),
    output_tokens      integer NOT NULL CHECK (output_tokens >= 0),
    llm_ms             integer NOT NULL CHECK (llm_ms >= 0),
    duration_ms        integer NOT NULL CHECK (duration_ms >= 0),  -- wall time, sandboxes included
    error              text,  -- the translation could not run at all
    prompts            jsonb NOT NULL DEFAULT '{}',  -- prompt names and versions
    UNIQUE (benchmark_run_id, model, mode, sample, target, run)
);
CREATE INDEX benchmark_score_model_idx ON benchmark_score (benchmark_run_id, model, mode);
