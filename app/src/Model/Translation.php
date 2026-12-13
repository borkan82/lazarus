<?php

declare(strict_types=1);

namespace App\Model;

use DateTimeImmutable;

final readonly class Translation
{
    /**
     * @param list<TestRun> $runs the test runs of the last attempt
     * @param ?string $runtimeSha256 the runtime the tests ran with (record.runtime_sha256)
     */
    public function __construct(
        public int $id,
        public string $target,
        public string $mode,
        public string $model,
        public string $promptName,
        public int $promptVersion,
        public string $status,
        public int $attempts,
        public string $stopReason,
        public ?string $code,
        public DateTimeImmutable $createdAt,
        public array $runs = [],
        public ?string $runtimeSha256 = null,
    ) {
    }

    public function passed(): bool
    {
        return $this->status === 'passed';
    }

    public function passedRuns(): int
    {
        return count(array_filter($this->runs, static fn (TestRun $run): bool => $run->passed));
    }

    /** @return array<string, mixed> */
    public function toArray(): array
    {
        return [
            'id' => $this->id,
            'target' => $this->target,
            'mode' => $this->mode,
            'model' => $this->model,
            'prompt' => $this->promptName . '@v' . $this->promptVersion,
            'status' => $this->status,
            'attempts' => $this->attempts,
            'stop_reason' => $this->stopReason,
            'code' => $this->code,
            'created_at' => $this->createdAt->format(DATE_ATOM),
            'test_runs' => array_map(static fn (TestRun $run): array => $run->toArray(), $this->runs),
        ];
    }
}
