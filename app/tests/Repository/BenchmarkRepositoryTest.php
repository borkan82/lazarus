<?php

declare(strict_types=1);

namespace App\Tests\Repository;

use App\Repository\BenchmarkRepository;
use App\Tests\Benchmarks;
use App\Tests\DatabaseTestCase;

/** Reads the rows `make bench-import` writes (engine/src/engine/benchmark/db.py). */
final class BenchmarkRepositoryTest extends DatabaseTestCase
{
    public function testRunsNewestFirstWithTheirScores(): void
    {
        $repository = new BenchmarkRepository($this->db);
        self::assertSame([], $repository->all());
        self::assertNull($repository->find(1));

        $older = Benchmarks::insert($this->pdo, 'older', [['m', 'program', 's', 'python', 1, true, '85.00']]);
        $newer = Benchmarks::insert(
            $this->pdo,
            'newer',
            [['m', 'expressions', 's', 'php', 1, false, '15.00']],
            runs: 3,
            expected: 6,
            startedAt: '2026-12-13 10:00:00+00',
            config: ['unload_models' => ['m'], 'git_commit' => 'abc123'],
        );
        $undated = Benchmarks::insert($this->pdo, 'undated', [], startedAt: null);

        self::assertSame([$newer, $older, $undated], array_map(static fn ($r): int => $r->id, $repository->all()));
        $run = $repository->find($newer);
        self::assertNotNull($run);
        self::assertSame('newer', $run->key);
        self::assertSame(['m'], $run->models);
        self::assertSame(['expressions'], $run->modes);
        self::assertSame(['php'], $run->targets);
        self::assertSame(['s'], $run->samples);
        self::assertSame([3, 6, 1, 42, 3], [$run->runs, $run->expected, $run->done, $run->seed, $run->maxAttempts]);
        self::assertFalse($run->finished());
        self::assertSame(['m'], $run->unloadModels);
        self::assertSame('abc123', $run->gitCommit);
        self::assertNull($repository->find($undated)?->startedAt);

        $scores = $repository->scores($newer);
        self::assertCount(1, $scores);
        self::assertSame(['m', 'expressions', 's', 'php', 1, false], [
            $scores[0]->model, $scores[0]->mode, $scores[0]->sample, $scores[0]->target, $scores[0]->run, $scores[0]->passed,
        ]);
        self::assertSame('15.00', $scores[0]->score);
        self::assertSame([4, 4, 0, 40, 2500], [
            $scores[0]->testsTotal, $scores[0]->testsRan, $scores[0]->testsPassed, $scores[0]->outputTokens, $scores[0]->durationMs,
        ]);
    }
}
