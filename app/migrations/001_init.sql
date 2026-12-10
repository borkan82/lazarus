-- 001: projects, programs and their test cases, jobs, explanations,
-- translations and the test runs that prove them.
--
-- Program input and output are bytes (COBOL output is not always UTF-8).
-- The benchmark tables come with Phase 4.

CREATE TABLE project (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        text NOT NULL UNIQUE CHECK (length(name) BETWEEN 1 AND 100),
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE program (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id     bigint NOT NULL REFERENCES project (id) ON DELETE CASCADE,
    name           text NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
    source         text NOT NULL,
    source_sha256  char(64) NOT NULL,
    loc            integer NOT NULL CHECK (loc >= 0),
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, name)
);

CREATE TABLE test_case (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    program_id       bigint NOT NULL REFERENCES program (id) ON DELETE CASCADE,
    name             text NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
    input            bytea NOT NULL,
    -- Hand-checked output (the samples); NULL for an uploaded program, whose
    -- reference is what GnuCOBOL prints for the original.
    expected_output  bytea,
    UNIQUE (program_id, name)
);

CREATE TABLE job (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    program_id   bigint NOT NULL REFERENCES program (id) ON DELETE CASCADE,
    kind         text NOT NULL CHECK (kind IN ('explain', 'translate')),
    target       text CHECK (target IN ('python', 'php')),
    status       text NOT NULL DEFAULT 'queued'
                 CHECK (status IN ('queued', 'running', 'done', 'failed')),
    error        text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    started_at   timestamptz,
    finished_at  timestamptz,
    CHECK ((kind = 'translate') = (target IS NOT NULL))
);
CREATE INDEX job_program_idx ON job (program_id, created_at DESC);

CREATE TABLE explanation (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    program_id      bigint NOT NULL REFERENCES program (id) ON DELETE CASCADE,
    job_id          bigint UNIQUE REFERENCES job (id) ON DELETE SET NULL,
    model           text NOT NULL,
    prompt_version  integer NOT NULL,
    -- passed_checks: complete and names only things that exist; never "correct"
    status          text NOT NULL CHECK (status IN ('passed_checks', 'failed_checks')),
    summary         text NOT NULL,
    paragraphs      jsonb NOT NULL,
    problems        jsonb NOT NULL DEFAULT '[]',
    record          jsonb NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE translation (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    program_id      bigint NOT NULL REFERENCES program (id) ON DELETE CASCADE,
    job_id          bigint UNIQUE REFERENCES job (id) ON DELETE SET NULL,
    target          text NOT NULL CHECK (target IN ('python', 'php')),
    mode            text NOT NULL CHECK (mode IN ('paragraphs', 'program')),
    model           text NOT NULL,
    prompt_name     text NOT NULL,
    prompt_version  integer NOT NULL,
    -- passed only when every test case gave the reference output
    status          text NOT NULL CHECK (status IN ('passed', 'failed')),
    attempts        integer NOT NULL CHECK (attempts >= 0),
    stop_reason     text NOT NULL,
    code            text,
    record          jsonb NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX translation_program_idx ON translation (program_id, target, created_at DESC);

CREATE TABLE test_run (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    translation_id  bigint NOT NULL REFERENCES translation (id) ON DELETE CASCADE,
    test_case_id    bigint NOT NULL REFERENCES test_case (id) ON DELETE CASCADE,
    passed          boolean NOT NULL,
    reference       bytea NOT NULL,
    actual_output   bytea NOT NULL,
    stderr          text NOT NULL DEFAULT '',
    diff            text NOT NULL DEFAULT '',
    duration_ms     integer NOT NULL CHECK (duration_ms >= 0),
    UNIQUE (translation_id, test_case_id)
);
