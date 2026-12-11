<?php

declare(strict_types=1);

namespace App\Repository;

use App\Database;
use App\Model\Job;
use DateTimeImmutable;

final readonly class JobRepository
{
    private const COLUMNS = 'id, program_id, kind, target, status, error, created_at, started_at, finished_at';

    public function __construct(private Database $db)
    {
    }

    public function create(int $programId, string $kind, ?string $target): Job
    {
        $statement = $this->db->pdo()->prepare(
            'INSERT INTO job (program_id, kind, target) VALUES (:program, :kind, :target)'
            . ' RETURNING ' . self::COLUMNS
        );
        $statement->execute(['program' => $programId, 'kind' => $kind, 'target' => $target]);
        $row = $statement->fetch();
        assert(is_array($row));

        return self::hydrate($row);
    }

    public function find(int $id): ?Job
    {
        $statement = $this->db->pdo()->prepare('SELECT ' . self::COLUMNS . ' FROM job WHERE id = :id');
        $statement->execute(['id' => $id]);
        $row = $statement->fetch();

        return is_array($row) ? self::hydrate($row) : null;
    }

    /** A queued or running job of this kind and target, if there is one. */
    public function findActive(int $programId, string $kind, ?string $target): ?Job
    {
        $statement = $this->db->pdo()->prepare(
            'SELECT ' . self::COLUMNS . ' FROM job WHERE program_id = :program AND kind = :kind'
            . ' AND target IS NOT DISTINCT FROM :target AND status IN (\'queued\', \'running\')'
            . ' ORDER BY id LIMIT 1'
        );
        $statement->execute(['program' => $programId, 'kind' => $kind, 'target' => $target]);
        $row = $statement->fetch();

        return is_array($row) ? self::hydrate($row) : null;
    }

    /** @return list<Job> newest first */
    public function forProgram(int $programId, int $limit = 20): array
    {
        $statement = $this->db->pdo()->prepare(
            'SELECT ' . self::COLUMNS . ' FROM job WHERE program_id = :program'
            . ' ORDER BY id DESC LIMIT :limit'
        );
        $statement->bindValue('program', $programId, \PDO::PARAM_INT);
        $statement->bindValue('limit', $limit, \PDO::PARAM_INT);
        $statement->execute();

        return array_values(array_map(self::hydrate(...), $statement->fetchAll()));
    }

    public function fail(int $id, string $error): void
    {
        $this->db->pdo()->prepare(
            'UPDATE job SET status = \'failed\', error = :error, finished_at = now() WHERE id = :id'
        )->execute(['id' => $id, 'error' => $error]);
    }

    /** @param array<string, mixed> $row */
    private static function hydrate(array $row): Job
    {
        $time = static fn (mixed $value): ?DateTimeImmutable => is_string($value) ? new DateTimeImmutable($value) : null;

        return new Job(
            (int) $row['id'],
            (int) $row['program_id'],
            (string) $row['kind'],
            is_string($row['target']) ? $row['target'] : null,
            (string) $row['status'],
            is_string($row['error']) ? $row['error'] : null,
            new DateTimeImmutable((string) $row['created_at']),
            $time($row['started_at']),
            $time($row['finished_at']),
        );
    }
}
