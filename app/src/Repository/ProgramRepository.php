<?php

declare(strict_types=1);

namespace App\Repository;

use App\Database;
use App\Model\Program;
use DateTimeImmutable;
use PDO;
use PDOException;
use Throwable;

final readonly class ProgramRepository
{
    private const SELECT = 'SELECT p.id, p.project_id, p.name, p.source, p.loc, p.created_at,'
        . ' (SELECT count(*) FROM test_case c WHERE c.program_id = p.id) AS test_cases'
        . ' FROM program p';

    public function __construct(private Database $db)
    {
    }

    /**
     * The program and its test cases, in one transaction.
     *
     * @param list<array{name: string, input: string, expected: ?string}> $cases
     * @throws DuplicateName when the project has a program with this name
     */
    public function create(int $projectId, string $name, string $source, array $cases): int
    {
        $pdo = $this->db->pdo();
        $pdo->beginTransaction();
        try {
            $statement = $pdo->prepare(
                'INSERT INTO program (project_id, name, source, source_sha256, loc)'
                . ' VALUES (:project, :name, :source, :sha, :loc) RETURNING id'
            );
            $statement->execute([
                'project' => $projectId,
                'name' => $name,
                'source' => $source,
                'sha' => hash('sha256', $source),
                'loc' => count(preg_split('/\R/', rtrim($source, "\r\n")) ?: []),
            ]);
            $programId = (int) $statement->fetchColumn();
            $insert = $pdo->prepare(
                'INSERT INTO test_case (program_id, name, input, expected_output)'
                . ' VALUES (:program, :name, :input, :expected)'
            );
            foreach ($cases as $case) {
                $insert->bindValue('program', $programId, PDO::PARAM_INT);
                $insert->bindValue('name', $case['name']);
                $insert->bindValue('input', $case['input'], PDO::PARAM_LOB);
                $insert->bindValue('expected', $case['expected'], $case['expected'] === null ? PDO::PARAM_NULL : PDO::PARAM_LOB);
                $insert->execute();
            }
            $pdo->commit();
        } catch (Throwable $error) {
            $pdo->rollBack();
            if ($error instanceof PDOException && $error->getCode() === '23505') {
                throw new DuplicateName($name, $error);
            }
            throw $error;
        }

        return $programId;
    }

    public function find(int $id): ?Program
    {
        $statement = $this->db->pdo()->prepare(self::SELECT . ' WHERE p.id = :id');
        $statement->execute(['id' => $id]);
        $row = $statement->fetch();

        return is_array($row) ? self::hydrate($row) : null;
    }

    /** @return list<Program> */
    public function forProject(int $projectId): array
    {
        $statement = $this->db->pdo()->prepare(
            self::SELECT . ' WHERE p.project_id = :project ORDER BY lower(p.name), p.id'
        );
        $statement->execute(['project' => $projectId]);

        return array_values(array_map(self::hydrate(...), $statement->fetchAll()));
    }

    /** The SHA-256 of a program's stored source, found by name; null when the project has no such program. */
    public function sourceSha256(int $projectId, string $name): ?string
    {
        $statement = $this->db->pdo()->prepare(
            'SELECT source_sha256 FROM program WHERE project_id = :project AND name = :name'
        );
        $statement->execute(['project' => $projectId, 'name' => $name]);
        $sha = $statement->fetchColumn();

        return is_string($sha) ? $sha : null;
    }

    /** @return list<string> the test case names of a program */
    public function caseNames(int $programId): array
    {
        $statement = $this->db->pdo()->prepare(
            'SELECT name FROM test_case WHERE program_id = :program ORDER BY name'
        );
        $statement->execute(['program' => $programId]);

        /** @var list<string> */
        return $statement->fetchAll(PDO::FETCH_COLUMN);
    }

    /** @return array<string, string> test case name => input bytes, by name */
    public function inputs(int $programId): array
    {
        $statement = $this->db->pdo()->prepare(
            'SELECT name, input FROM test_case WHERE program_id = :program ORDER BY name'
        );
        $statement->execute(['program' => $programId]);
        $inputs = [];
        foreach ($statement->fetchAll() as $row) {
            $inputs[(string) $row['name']] = Database::bytes($row['input']);
        }

        return $inputs;
    }

    /** @param array<string, mixed> $row */
    private static function hydrate(array $row): Program
    {
        return new Program(
            (int) $row['id'],
            (int) $row['project_id'],
            (string) $row['name'],
            (string) $row['source'],
            (int) $row['loc'],
            (int) $row['test_cases'],
            new DateTimeImmutable((string) $row['created_at']),
        );
    }
}
