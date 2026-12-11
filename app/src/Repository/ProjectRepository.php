<?php

declare(strict_types=1);

namespace App\Repository;

use App\Database;
use App\Model\Project;
use DateTimeImmutable;
use PDOException;

final readonly class ProjectRepository
{
    public function __construct(private Database $db)
    {
    }

    /** @return list<Project> */
    public function all(): array
    {
        $statement = $this->db->pdo()->prepare('SELECT id, name, created_at FROM project ORDER BY lower(name), id');
        $statement->execute();

        return array_values(array_map(self::hydrate(...), $statement->fetchAll()));
    }

    public function find(int $id): ?Project
    {
        $statement = $this->db->pdo()->prepare('SELECT id, name, created_at FROM project WHERE id = :id');
        $statement->execute(['id' => $id]);
        $row = $statement->fetch();

        return is_array($row) ? self::hydrate($row) : null;
    }

    public function findByName(string $name): ?Project
    {
        $statement = $this->db->pdo()->prepare('SELECT id, name, created_at FROM project WHERE name = :name');
        $statement->execute(['name' => $name]);
        $row = $statement->fetch();

        return is_array($row) ? self::hydrate($row) : null;
    }

    /** @throws DuplicateName when a project with this name exists */
    public function create(string $name): Project
    {
        try {
            $statement = $this->db->pdo()->prepare(
                'INSERT INTO project (name) VALUES (:name) RETURNING id, name, created_at'
            );
            $statement->execute(['name' => $name]);
        } catch (PDOException $error) {
            if ($error->getCode() === '23505') {
                throw new DuplicateName($name, $error);
            }
            throw $error;
        }
        $row = $statement->fetch();
        assert(is_array($row));

        return self::hydrate($row);
    }

    /** @param array<string, mixed> $row */
    private static function hydrate(array $row): Project
    {
        return new Project(
            (int) $row['id'],
            (string) $row['name'],
            new DateTimeImmutable((string) $row['created_at']),
        );
    }
}
