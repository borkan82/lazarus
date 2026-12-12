<?php

declare(strict_types=1);

namespace App\Repository;

use App\Database;
use App\Model\BenchmarkRun;
use App\Model\BenchmarkScore;
use DateTimeImmutable;

/** The benchmarks loaded by `make bench-import` (app/migrations/002_benchmark.sql). */
final readonly class BenchmarkRepository
{
    private const RUN_COLUMNS = 'r.id, r.bench_key, r.started_at, r.models, r.modes, r.targets,'
        . ' r.sample_set, r.runs, r.status, r.translations_expected, r.config, r.imported_at,'
        . ' (SELECT count(*) FROM benchmark_score s WHERE s.benchmark_run_id = r.id) AS done';

    public function __construct(private Database $db)
    {
    }

    /** @return list<BenchmarkRun> newest first */
    public function all(): array
    {
        $statement = $this->db->pdo()->prepare(
            'SELECT ' . self::RUN_COLUMNS . ' FROM benchmark_run r'
            . ' ORDER BY r.started_at DESC NULLS LAST, r.id DESC'
        );
        $statement->execute();

        return array_values(array_map($this->run(...), $statement->fetchAll()));
    }

    public function find(int $id): ?BenchmarkRun
    {
        $statement = $this->db->pdo()->prepare('SELECT ' . self::RUN_COLUMNS . ' FROM benchmark_run r WHERE r.id = :id');
        $statement->execute(['id' => $id]);
        $row = $statement->fetch();

        return is_array($row) ? $this->run($row) : null;
    }

    /** @return list<BenchmarkScore> */
    public function scores(int $runId): array
    {
        $statement = $this->db->pdo()->prepare(
            'SELECT model, mode, sample, target, run, passed, tests_total, tests_ran, tests_passed,'
            . ' repair_attempts, max_attempts, explanation_ok, score, output_tokens, duration_ms, error'
            . ' FROM benchmark_score WHERE benchmark_run_id = :run ORDER BY id'
        );
        $statement->execute(['run' => $runId]);
        $scores = [];
        foreach ($statement->fetchAll() as $row) {
            $scores[] = new BenchmarkScore(
                (string) $row['model'],
                (string) $row['mode'],
                (string) $row['sample'],
                (string) $row['target'],
                (int) $row['run'],
                (bool) $row['passed'],
                (int) $row['tests_total'],
                (int) $row['tests_ran'],
                (int) $row['tests_passed'],
                (int) $row['repair_attempts'],
                (int) $row['max_attempts'],
                (bool) $row['explanation_ok'],
                (string) $row['score'],
                (int) $row['output_tokens'],
                (int) $row['duration_ms'],
                is_string($row['error']) ? $row['error'] : null,
            );
        }

        return $scores;
    }

    /** @param array<string, mixed> $row */
    private function run(array $row): BenchmarkRun
    {
        $config = self::json($row['config']);

        return new BenchmarkRun(
            (int) $row['id'],
            (string) $row['bench_key'],
            is_string($row['started_at']) ? new DateTimeImmutable($row['started_at']) : null,
            self::strings(self::json($row['models'])),
            self::strings(self::json($row['modes'])),
            self::strings(self::json($row['targets'])),
            self::strings(self::json($row['sample_set'])),
            (int) $row['runs'],
            (string) $row['status'],
            (int) $row['translations_expected'],
            (int) $row['done'],
            is_int($config['seed'] ?? null) ? $config['seed'] : 0,
            is_int($config['max_attempts'] ?? null) ? $config['max_attempts'] : 0,
            self::strings($config['unload_models'] ?? []),
            is_string($config['git_commit'] ?? null) ? $config['git_commit'] : null,
            new DateTimeImmutable((string) $row['imported_at']),
        );
    }

    /** @return array<mixed> */
    private static function json(mixed $value): array
    {
        $decoded = is_string($value) ? json_decode($value, true) : null;

        return is_array($decoded) ? $decoded : [];
    }

    /** @return list<string> */
    private static function strings(mixed $value): array
    {
        return is_array($value) ? array_values(array_map('strval', array_filter($value, 'is_string'))) : [];
    }
}
