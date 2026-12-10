<?php

declare(strict_types=1);

namespace App;

use PDO;
use RuntimeException;
use Throwable;

/**
 * Applies the plain SQL files in migrations/ (NNN_description.sql) in order,
 * each in its own transaction, and records them in schema_migrations. An
 * applied migration is never run again or changed.
 */
final readonly class Migrator
{
    private const NAME = '/^\d{3}_[a-z0-9_]+\.sql$/';

    public function __construct(private PDO $pdo, private string $dir)
    {
    }

    /** @return list<string> the migrations applied now, in order */
    public function migrate(): array
    {
        $this->pdo->exec(
            'CREATE TABLE IF NOT EXISTS schema_migrations ('
            . ' version text PRIMARY KEY,'
            . ' applied_at timestamptz NOT NULL DEFAULT now())'
        );
        $statement = $this->pdo->prepare('SELECT version FROM schema_migrations');
        $statement->execute();
        /** @var list<string> $applied */
        $applied = $statement->fetchAll(PDO::FETCH_COLUMN);

        $done = [];
        foreach (self::pending($this->files(), $applied) as $file) {
            $sql = file_get_contents($this->dir . '/' . $file);
            if ($sql === false) {
                throw new RuntimeException("Cannot read migration {$file}");
            }
            $this->pdo->beginTransaction();
            try {
                $this->pdo->exec($sql);
                $this->pdo->prepare('INSERT INTO schema_migrations (version) VALUES (:version)')
                    ->execute(['version' => $file]);
                $this->pdo->commit();
            } catch (Throwable $error) {
                $this->pdo->rollBack();
                throw new RuntimeException("Migration {$file} failed: {$error->getMessage()}", 0, $error);
            }
            $done[] = $file;
        }

        return $done;
    }

    /**
     * The files not applied yet, in name order.
     *
     * @param list<string> $files
     * @param list<string> $applied
     * @return list<string>
     */
    public static function pending(array $files, array $applied): array
    {
        foreach ($files as $file) {
            if (!preg_match(self::NAME, $file)) {
                throw new RuntimeException("Migration file {$file} is not named NNN_description.sql");
            }
        }
        $pending = array_values(array_diff($files, $applied));
        sort($pending, SORT_STRING);

        return $pending;
    }

    /** @return list<string> */
    private function files(): array
    {
        $files = glob($this->dir . '/*.sql');

        return array_map('basename', $files === false ? [] : $files);
    }
}
