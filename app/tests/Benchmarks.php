<?php

declare(strict_types=1);

namespace App\Tests;

use PDO;

/** Inserts benchmark rows as `make bench-import` (engine/src/engine/benchmark/db.py) does. */
final class Benchmarks
{
    /**
     * @param list<array{0: string, 1: string, 2: string, 3: string, 4: int, 5: bool, 6: string}> $scores
     *     model, mode, sample, target, run, passed, score
     * @param array<string, mixed> $config
     */
    public static function insert(
        PDO $pdo,
        string $key,
        array $scores,
        int $runs = 1,
        int $expected = 0,
        ?string $startedAt = '2026-12-12 10:00:00+00',
        array $config = [],
    ): int {
        $models = array_values(array_unique(array_column($scores, 0)));
        $modes = array_values(array_unique(array_column($scores, 1)));
        $samples = array_values(array_unique(array_column($scores, 2)));
        $targets = array_values(array_unique(array_column($scores, 3)));
        $expected = $expected > 0 ? $expected : count($scores);
        $insert = $pdo->prepare(
            'INSERT INTO benchmark_run (bench_key, started_at, models, modes, targets, sample_set, runs,'
            . ' status, translations_expected, config)'
            . ' VALUES (:key, :started, :models, :modes, :targets, :samples, :runs, :status, :expected, :config)'
            . ' RETURNING id'
        );
        $insert->execute([
            'key' => $key,
            'started' => $startedAt,
            'models' => json_encode($models),
            'modes' => json_encode($modes),
            'targets' => json_encode($targets),
            'samples' => json_encode($samples),
            'runs' => $runs,
            'status' => count($scores) >= $expected ? 'finished' : 'unfinished',
            'expected' => $expected,
            'config' => json_encode($config + ['seed' => 42, 'max_attempts' => 3, 'unload_models' => []]),
        ]);
        $runId = (int) $insert->fetchColumn();
        $score = $pdo->prepare(
            'INSERT INTO benchmark_score (benchmark_run_id, model, mode, sample, target, run, passed,'
            . ' tests_total, tests_ran, tests_passed, repair_attempts, max_attempts, explanation_ok, score,'
            . ' score_runs, score_tests, score_repairs, score_explanation, prompt_tokens, output_tokens,'
            . ' llm_ms, duration_ms)'
            . ' VALUES (:run_id, :model, :mode, :sample, :target, :run, :passed, 4, 4, :tests_passed, 1, 3,'
            . ' true, :score, 1, 1, 1, 1, 100, :tokens, 500, :ms)'
        );
        foreach ($scores as [$model, $mode, $sample, $target, $run, $passed, $value]) {
            $score->bindValue('run_id', $runId, PDO::PARAM_INT);
            $score->bindValue('model', $model);
            $score->bindValue('mode', $mode);
            $score->bindValue('sample', $sample);
            $score->bindValue('target', $target);
            $score->bindValue('run', $run, PDO::PARAM_INT);
            $score->bindValue('passed', $passed, PDO::PARAM_BOOL);
            $score->bindValue('tests_passed', $passed ? 4 : 0, PDO::PARAM_INT);
            $score->bindValue('score', $value);
            $score->bindValue('tokens', 40, PDO::PARAM_INT);
            $score->bindValue('ms', 2500, PDO::PARAM_INT);
            $score->execute();
        }

        return $runId;
    }
}
