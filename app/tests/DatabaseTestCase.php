<?php

declare(strict_types=1);

namespace App\Tests;

use App\Config;
use App\Database;
use App\Migrator;
use PDO;
use PHPUnit\Framework\TestCase;

/**
 * Each test gets its own throwaway schema in the real PostgreSQL, with every
 * migration applied, so tests never see or change the app's own data.
 * `make test` runs PHPUnit in the app container, where the database is up.
 */
abstract class DatabaseTestCase extends TestCase
{
    protected PDO $pdo;
    protected Database $db;
    /** @var list<string> */
    protected array $applied = [];
    private string $schema;

    protected function setUp(): void
    {
        $config = Config::fromEnvironment(getenv());
        $this->pdo = Database::connect($config);
        $this->schema = 'test_' . bin2hex(random_bytes(6));
        $this->pdo->exec("CREATE SCHEMA {$this->schema}");
        $this->pdo->exec("SET search_path TO {$this->schema}");
        $this->applied = (new Migrator($this->pdo, dirname(__DIR__) . '/migrations'))->migrate();
        $this->db = new Database($config, $this->pdo);
    }

    protected function tearDown(): void
    {
        $this->pdo->exec("DROP SCHEMA {$this->schema} CASCADE");
    }

    /** @return array<mixed> every row of a fixed query, fetched in the given mode */
    protected function rows(string $sql, int $mode = PDO::FETCH_ASSOC): array
    {
        $statement = $this->pdo->prepare($sql);
        $statement->execute();

        return $statement->fetchAll($mode);
    }

    /** The first column of the first row of a fixed query. */
    protected function scalar(string $sql): mixed
    {
        $statement = $this->pdo->prepare($sql);
        $statement->execute();

        return $statement->fetchColumn();
    }
}
