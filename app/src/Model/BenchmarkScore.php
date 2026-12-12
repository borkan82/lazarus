<?php

declare(strict_types=1);

namespace App\Model;

/**
 * One scored translation of a benchmark (benchmark_score). Scores are decimal
 * strings from PostgreSQL numeric, kept as strings: they are only shown and
 * averaged for display, never used to decide anything.
 */
final readonly class BenchmarkScore
{
    public function __construct(
        public string $model,
        public string $mode,
        public string $sample,
        public string $target,
        public int $run,
        public bool $passed,
        public int $testsTotal,
        public int $testsRan,
        public int $testsPassed,
        public int $attempts,
        public int $maxAttempts,
        public bool $explanationOk,
        public string $score,
        public int $outputTokens,
        public int $durationMs,
        public ?string $error,
    ) {
    }
}
