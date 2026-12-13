<?php

declare(strict_types=1);

namespace App\Repository;

use App\Database;
use App\Model\Explanation;
use App\Model\TestRun;
use App\Model\Translation;
use DateTimeImmutable;

/** Explanations and translations, as the worker stored them. */
final readonly class ResultRepository
{
    public function __construct(private Database $db)
    {
    }

    public function latestExplanation(int $programId): ?Explanation
    {
        $statement = $this->db->pdo()->prepare(
            'SELECT id, model, prompt_version, status, summary, paragraphs, problems, created_at'
            . ' FROM explanation WHERE program_id = :program ORDER BY id DESC LIMIT 1'
        );
        $statement->execute(['program' => $programId]);
        $row = $statement->fetch();
        if (!is_array($row)) {
            return null;
        }
        $paragraphs = json_decode((string) $row['paragraphs'], true);
        $problems = json_decode((string) $row['problems'], true);

        return new Explanation(
            (int) $row['id'],
            (string) $row['model'],
            (int) $row['prompt_version'],
            (string) $row['status'],
            (string) $row['summary'],
            is_array($paragraphs) ? array_map('strval', array_filter($paragraphs, 'is_string')) : [],
            is_array($problems) ? array_values(array_map('strval', array_filter($problems, 'is_string'))) : [],
            new DateTimeImmutable((string) $row['created_at']),
        );
    }

    public function latestTranslation(int $programId, string $target): ?Translation
    {
        $statement = $this->db->pdo()->prepare(
            'SELECT id FROM translation WHERE program_id = :program AND target = :target'
            . ' ORDER BY id DESC LIMIT 1'
        );
        $statement->execute(['program' => $programId, 'target' => $target]);
        $id = $statement->fetchColumn();

        return $id === false ? null : $this->translation((int) $id);
    }

    /** The newest translation that passed its tests, even when a newer one failed. */
    public function latestPassedTranslation(int $programId, string $target): ?Translation
    {
        $statement = $this->db->pdo()->prepare(
            "SELECT id FROM translation WHERE program_id = :program AND target = :target AND status = 'passed'"
            . ' ORDER BY id DESC LIMIT 1'
        );
        $statement->execute(['program' => $programId, 'target' => $target]);
        $id = $statement->fetchColumn();

        return $id === false ? null : $this->translation((int) $id);
    }

    /**
     * The status of the newest translation per program and target, for every
     * program of a project; a program or target never translated is absent.
     *
     * @return array<int, array<string, string>> program id => target => 'passed' or 'failed'
     */
    public function latestStatuses(int $projectId): array
    {
        $statement = $this->db->pdo()->prepare(
            'SELECT DISTINCT ON (t.program_id, t.target) t.program_id, t.target, t.status'
            . ' FROM translation t JOIN program p ON p.id = t.program_id'
            . ' WHERE p.project_id = :project ORDER BY t.program_id, t.target, t.id DESC'
        );
        $statement->execute(['project' => $projectId]);
        $statuses = [];
        foreach ($statement->fetchAll() as $row) {
            $statuses[(int) $row['program_id']][(string) $row['target']] = (string) $row['status'];
        }

        return $statuses;
    }

    public function translation(int $id): ?Translation
    {
        $statement = $this->db->pdo()->prepare(
            'SELECT id, target, mode, model, prompt_name, prompt_version, status, attempts,'
            . " stop_reason, code, created_at, record->>'runtime_sha256' AS runtime_sha256"
            . ' FROM translation WHERE id = :id'
        );
        $statement->execute(['id' => $id]);
        $row = $statement->fetch();
        if (!is_array($row)) {
            return null;
        }

        return new Translation(
            (int) $row['id'],
            (string) $row['target'],
            (string) $row['mode'],
            (string) $row['model'],
            (string) $row['prompt_name'],
            (int) $row['prompt_version'],
            (string) $row['status'],
            (int) $row['attempts'],
            (string) $row['stop_reason'],
            is_string($row['code']) ? $row['code'] : null,
            new DateTimeImmutable((string) $row['created_at']),
            $this->runs($id),
            is_string($row['runtime_sha256']) ? $row['runtime_sha256'] : null,
        );
    }

    /** @return list<TestRun> */
    private function runs(int $translationId): array
    {
        $statement = $this->db->pdo()->prepare(
            'SELECT c.name, r.passed, r.reference, r.actual_output, r.stderr, r.diff, r.duration_ms'
            . ' FROM test_run r JOIN test_case c ON c.id = r.test_case_id'
            . ' WHERE r.translation_id = :translation ORDER BY c.name'
        );
        $statement->execute(['translation' => $translationId]);
        $runs = [];
        foreach ($statement->fetchAll() as $row) {
            $runs[] = new TestRun(
                (string) $row['name'],
                (bool) $row['passed'],
                Database::bytes($row['reference']),
                Database::bytes($row['actual_output']),
                (string) $row['stderr'],
                (string) $row['diff'],
                (int) $row['duration_ms'],
            );
        }

        return $runs;
    }
}
