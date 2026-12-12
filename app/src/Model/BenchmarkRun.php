<?php

declare(strict_types=1);

namespace App\Model;

use DateTimeImmutable;

/** One benchmark, as `make bench-import` stored it (benchmark_run). */
final readonly class BenchmarkRun
{
    /**
     * @param list<string> $models
     * @param list<string> $modes
     * @param list<string> $targets
     * @param list<string> $samples
     * @param list<string> $unloadModels models Ollama unloaded after every request
     */
    public function __construct(
        public int $id,
        public string $key,
        public ?DateTimeImmutable $startedAt,
        public array $models,
        public array $modes,
        public array $targets,
        public array $samples,
        public int $runs,
        public string $status,
        public int $expected,
        public int $done,
        public int $seed,
        public int $maxAttempts,
        public array $unloadModels,
        public ?string $gitCommit,
        public DateTimeImmutable $importedAt,
    ) {
    }

    public function finished(): bool
    {
        return $this->status === 'finished';
    }

    /** @return array<string, mixed> */
    public function toArray(): array
    {
        return [
            'id' => $this->id,
            'key' => $this->key,
            'started_at' => $this->startedAt?->format(DATE_ATOM),
            'models' => $this->models,
            'modes' => $this->modes,
            'targets' => $this->targets,
            'samples' => $this->samples,
            'runs' => $this->runs,
            'status' => $this->status,
            'translations_expected' => $this->expected,
            'translations_done' => $this->done,
            'seed' => $this->seed,
            'max_attempts' => $this->maxAttempts,
            'unload_models' => $this->unloadModels,
            'git_commit' => $this->gitCommit,
            'imported_at' => $this->importedAt->format(DATE_ATOM),
        ];
    }
}
