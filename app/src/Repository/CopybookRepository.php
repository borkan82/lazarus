<?php

declare(strict_types=1);

namespace App\Repository;

use App\Database;
use App\Model\Copybook;
use DateTimeImmutable;
use PDOException;
use Throwable;

final readonly class CopybookRepository
{
    public function __construct(private Database $db)
    {
    }

    /** @return list<Copybook> the copybooks of a project, by name */
    public function forProject(int $projectId): array
    {
        $statement = $this->db->pdo()->prepare(
            'SELECT id, project_id, name, source, source_sha256, created_at FROM copybook'
            . ' WHERE project_id = :project ORDER BY upper(name)'
        );
        $statement->execute(['project' => $projectId]);

        return array_values(array_map(self::hydrate(...), $statement->fetchAll()));
    }

    /**
     * Name => text of every copybook of a project: what engine-api needs to read a program.
     *
     * @return array<string, string>
     */
    public function sources(int $projectId): array
    {
        $statement = $this->db->pdo()->prepare(
            'SELECT name, source FROM copybook WHERE project_id = :project ORDER BY upper(name)'
        );
        $statement->execute(['project' => $projectId]);
        $sources = [];
        foreach ($statement->fetchAll() as $row) {
            $sources[(string) $row['name']] = (string) $row['source'];
        }

        return $sources;
    }

    /**
     * Stores several copybooks in one transaction: all of them or none.
     *
     * @param array<string, string> $copybooks name => text
     * @throws DuplicateName when the project already has a copybook with one of these names (in any case)
     */
    public function create(int $projectId, array $copybooks): void
    {
        $pdo = $this->db->pdo();
        $pdo->beginTransaction();
        $name = '';
        try {
            $insert = $pdo->prepare(
                'INSERT INTO copybook (project_id, name, source, source_sha256)'
                . ' VALUES (:project, :name, :source, :sha)'
            );
            foreach ($copybooks as $name => $source) {
                $insert->execute([
                    'project' => $projectId,
                    'name' => (string) $name,
                    'source' => $source,
                    'sha' => hash('sha256', $source),
                ]);
            }
            $pdo->commit();
        } catch (Throwable $error) {
            $pdo->rollBack();
            if ($error instanceof PDOException && $error->getCode() === '23505') {
                throw new DuplicateName((string) $name, $error);
            }
            throw $error;
        }
    }

    /** @param array<string, mixed> $row */
    private static function hydrate(array $row): Copybook
    {
        $source = (string) $row['source'];

        return new Copybook(
            (int) $row['id'],
            (int) $row['project_id'],
            (string) $row['name'],
            count(preg_split('/\R/', rtrim($source, "\r\n")) ?: []),
            (string) $row['source_sha256'],
            new DateTimeImmutable((string) $row['created_at']),
        );
    }
}
