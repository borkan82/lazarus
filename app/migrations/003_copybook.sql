-- 003: copybooks, shared by the programs of a project.
--
-- A program's COPY name is looked up in its project, without regard to case,
-- so a project cannot hold two copybooks whose names differ only in case.
-- The name is a COBOL word: letters, digits and inner hyphens, at most 31.

CREATE TABLE copybook (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id     bigint NOT NULL REFERENCES project (id) ON DELETE CASCADE,
    name           text NOT NULL
                   CHECK (name ~ '^[A-Za-z0-9]([A-Za-z0-9-]{0,29}[A-Za-z0-9])?$'),
    source         text NOT NULL,
    source_sha256  char(64) NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX copybook_project_name ON copybook (project_id, upper(name));
