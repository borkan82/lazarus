<?php

declare(strict_types=1);

namespace App\Tests\Service;

use App\Model\BenchmarkRun;
use App\Model\BenchmarkScore;
use App\Service\BenchmarkReport;
use DateTimeImmutable;
use PHPUnit\Framework\TestCase;

final class BenchmarkReportTest extends TestCase
{
    public function testGroupsFollowTheBenchmarkOrderAndRoundHalfUp(): void
    {
        $report = BenchmarkReport::build($this->benchmark(['b-model', 'a-model'], ['paragraphs', 'expressions']), [
            $this->score('a-model', 'expressions', 'one', 'python', 1, true, '100.00'),
            $this->score('b-model', 'expressions', 'one', 'python', 1, false, '15.00'),
            $this->score('b-model', 'paragraphs', 'one', 'python', 1, true, '92.50'),
            $this->score('b-model', 'paragraphs', 'two', 'python', 1, false, '77.55'),
        ]);

        self::assertSame(
            [['b-model', 'paragraphs'], ['b-model', 'expressions'], ['a-model', 'expressions']],
            array_map(static fn (array $g): array => [$g['model'], $g['mode']], $report->groups),
        );
        $first = $report->groups[0];
        self::assertSame('85.0', $first['mean_score'], '(92.50 + 77.55) / 2 = 85.025');
        self::assertSame(1, $first['passed']);
        self::assertSame(2, $first['cells']);
        self::assertSame(2, $first['pairs_per_run']);
        self::assertSame(100, $first['explanation_percent']);
        self::assertSame(3, $first['mean_seconds'], '2.5 s rounds half up');
        self::assertSame('15.0', $report->groups[1]['mean_score']);
        self::assertSame('100.0', $report->groups[2]['mean_score']);
    }

    public function testRunsPairsAndStabilityLeaveAnUnfinishedRunOut(): void
    {
        $report = BenchmarkReport::build($this->benchmark(['m'], ['expressions'], ['two', 'one'], ['php', 'python']), [
            $this->score('m', 'expressions', 'one', 'python', 1, true),
            $this->score('m', 'expressions', 'one', 'php', 1, false),
            $this->score('m', 'expressions', 'two', 'python', 1, true),
            $this->score('m', 'expressions', 'two', 'php', 1, true),
            $this->score('m', 'expressions', 'one', 'python', 2, false),
        ]);

        $group = $report->groups[0];
        self::assertSame([
            ['run' => 1, 'passed' => 3, 'done' => 4],
            ['run' => 2, 'passed' => 0, 'done' => 1],
        ], $group['per_run']);
        self::assertTrue($group['stable'], 'run 2 is unfinished, so it is not compared');
        self::assertSame([
            ['model' => 'm', 'mode' => 'expressions', 'sample' => 'two', 'target' => 'php', 'passed' => 1, 'done' => 1],
            ['model' => 'm', 'mode' => 'expressions', 'sample' => 'two', 'target' => 'python', 'passed' => 1, 'done' => 1],
            ['model' => 'm', 'mode' => 'expressions', 'sample' => 'one', 'target' => 'php', 'passed' => 0, 'done' => 1],
            ['model' => 'm', 'mode' => 'expressions', 'sample' => 'one', 'target' => 'python', 'passed' => 1, 'done' => 2],
        ], $report->pairs);
        self::assertSame('m', $report->toArray()['groups'][0]['model']);
    }

    public function testDifferentCompleteRunsAreNotStable(): void
    {
        $report = BenchmarkReport::build($this->benchmark(['m'], ['program']), [
            $this->score('m', 'program', 'one', 'python', 1, true),
            $this->score('m', 'program', 'one', 'python', 2, false),
        ]);

        self::assertFalse($report->groups[0]['stable']);
    }

    public function testNoScores(): void
    {
        $report = BenchmarkReport::build($this->benchmark(['m'], ['program']), []);

        self::assertSame([], $report->groups);
        self::assertSame([], $report->pairs);
    }

    /**
     * @param list<string> $models
     * @param list<string> $modes
     * @param list<string> $samples
     * @param list<string> $targets
     */
    private function benchmark(array $models, array $modes, array $samples = ['one', 'two'], array $targets = ['python', 'php']): BenchmarkRun
    {
        $at = new DateTimeImmutable('2026-12-12T10:00:00Z');

        return new BenchmarkRun(1, 'k', $at, $models, $modes, $targets, $samples, 2, 'finished', 0, 0, 42, 3, [], null, $at);
    }

    private function score(
        string $model,
        string $mode,
        string $sample,
        string $target,
        int $run,
        bool $passed,
        string $score = '50.00',
    ): BenchmarkScore {
        return new BenchmarkScore($model, $mode, $sample, $target, $run, $passed, 4, 4, $passed ? 4 : 0, 1, 3, true, $score, 40, 2500, null);
    }
}
