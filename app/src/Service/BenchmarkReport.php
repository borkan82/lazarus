<?php

declare(strict_types=1);

namespace App\Service;

use App\Model\BenchmarkRun;
use App\Model\BenchmarkScore;

/**
 * The summary of one benchmark, the same as engine/src/engine/benchmark/scoring.py
 * writes to summary.md: per model and mode, and per sample and target.
 *
 * Means use integer arithmetic on hundredths (scores are numeric(5,2)), so no
 * float is involved; they are rounded half up for display.
 */
final readonly class BenchmarkReport
{
    /**
     * @param list<array{model: string, mode: string, cells: int, mean_score: string, passed: int,
     *     per_run: list<array{run: int, passed: int, done: int}>, pairs_per_run: int, stable: bool,
     *     explanation_percent: int, mean_output_tokens: int, mean_seconds: int}> $groups
     * @param list<array{model: string, mode: string, sample: string, target: string, passed: int, done: int}> $pairs
     */
    private function __construct(public BenchmarkRun $run, public array $groups, public array $pairs)
    {
    }

    /** @param list<BenchmarkScore> $scores */
    public static function build(BenchmarkRun $run, array $scores): self
    {
        $byGroup = [];
        foreach ($scores as $score) {
            $byGroup[$score->model][$score->mode][] = $score;
        }
        $groups = [];
        $pairs = [];
        foreach (self::ordered(array_keys($byGroup), $run->models) as $model) {
            foreach (self::ordered(array_keys($byGroup[$model]), $run->modes) as $mode) {
                $members = $byGroup[$model][$mode];
                $groups[] = self::group($model, $mode, $members);
                foreach (self::pairs($run, $members) as $pair) {
                    $pairs[] = ['model' => $model, 'mode' => $mode] + $pair;
                }
            }
        }

        return new self($run, $groups, $pairs);
    }

    /** @return array<string, mixed> */
    public function toArray(): array
    {
        return ['run' => $this->run->toArray(), 'groups' => $this->groups, 'pairs' => $this->pairs];
    }

    /**
     * @param non-empty-list<BenchmarkScore> $members
     * @return array{model: string, mode: string, cells: int, mean_score: string, passed: int,
     *     per_run: list<array{run: int, passed: int, done: int}>, pairs_per_run: int, stable: bool,
     *     explanation_percent: int, mean_output_tokens: int, mean_seconds: int}
     */
    private static function group(string $model, string $mode, array $members): array
    {
        $count = count($members);
        $hundredths = 0;
        $passed = 0;
        $explained = 0;
        $tokens = 0;
        $ms = 0;
        $runs = [];
        $pairKeys = [];
        foreach ($members as $score) {
            $hundredths += self::hundredths($score->score);
            $passed += (int) $score->passed;
            $explained += (int) $score->explanationOk;
            $tokens += $score->outputTokens;
            $ms += $score->durationMs;
            $runs[$score->run]['passed'] = ($runs[$score->run]['passed'] ?? 0) + (int) $score->passed;
            $runs[$score->run]['done'] = ($runs[$score->run]['done'] ?? 0) + 1;
            $pairKeys[$score->sample . "\0" . $score->target] = true;
        }
        ksort($runs);
        $pairsPerRun = count($pairKeys);
        $perRun = [];
        $complete = [];
        foreach ($runs as $number => $counts) {
            $perRun[] = ['run' => $number, 'passed' => $counts['passed'], 'done' => $counts['done']];
            if ($counts['done'] === $pairsPerRun) {
                $complete[$counts['passed']] = true;
            }
        }

        return [
            'model' => $model,
            'mode' => $mode,
            'cells' => $count,
            'mean_score' => self::tenths(self::divide($hundredths, $count)),
            'passed' => $passed,
            'per_run' => $perRun,
            'pairs_per_run' => $pairsPerRun,
            'stable' => count($complete) <= 1,
            'explanation_percent' => self::divide(100 * $explained, $count),
            'mean_output_tokens' => self::divide($tokens, $count),
            'mean_seconds' => self::divide($ms, 1000 * $count),
        ];
    }

    /**
     * @param list<BenchmarkScore> $members
     * @return list<array{sample: string, target: string, passed: int, done: int}>
     */
    private static function pairs(BenchmarkRun $run, array $members): array
    {
        $counts = [];
        foreach ($members as $score) {
            $counts[$score->sample][$score->target]['passed'] =
                ($counts[$score->sample][$score->target]['passed'] ?? 0) + (int) $score->passed;
            $counts[$score->sample][$score->target]['done'] =
                ($counts[$score->sample][$score->target]['done'] ?? 0) + 1;
        }
        $pairs = [];
        foreach (self::ordered(array_keys($counts), $run->samples) as $sample) {
            foreach (self::ordered(array_keys($counts[$sample]), $run->targets) as $target) {
                $pairs[] = ['sample' => $sample, 'target' => $target] + $counts[$sample][$target];
            }
        }

        return $pairs;
    }

    /**
     * The keys in the benchmark's own order, then any it does not list, sorted.
     *
     * @param list<int|string> $keys
     * @param list<string> $order
     * @return list<string>
     */
    private static function ordered(array $keys, array $order): array
    {
        $keys = array_map('strval', $keys);
        $known = array_values(array_intersect($order, $keys));
        $other = array_values(array_diff($keys, $order));
        sort($other);

        return [...$known, ...$other];
    }

    /** "90.75" -> 9075 */
    private static function hundredths(string $decimal): int
    {
        if (preg_match('/^(-?)(\d+)(?:\.(\d{1,2}))?/', $decimal, $match) !== 1) {
            return 0;
        }
        $value = (int) $match[2] * 100 + (int) str_pad($match[3] ?? '', 2, '0');

        return $match[1] === '-' ? -$value : $value;
    }

    /** 9075 hundredths -> "90.8" (half up) */
    private static function tenths(int $hundredths): string
    {
        $tenths = intdiv($hundredths + 5, 10);

        return intdiv($tenths, 10) . '.' . ($tenths % 10);
    }

    /** Integer division rounded half up, for non-negative values. */
    private static function divide(int $sum, int $count): int
    {
        return $count === 0 ? 0 : intdiv(2 * $sum + $count, 2 * $count);
    }
}
