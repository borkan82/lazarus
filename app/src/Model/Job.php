<?php

declare(strict_types=1);

namespace App\Model;

use DateTimeImmutable;

final readonly class Job
{
    public const KINDS = ['explain', 'translate'];
    public const TARGETS = ['python', 'php'];

    public function __construct(
        public int $id,
        public int $programId,
        public string $kind,
        public ?string $target,
        public string $status,
        public ?string $error,
        public DateTimeImmutable $createdAt,
        public ?DateTimeImmutable $startedAt,
        public ?DateTimeImmutable $finishedAt,
    ) {
    }

    public function active(): bool
    {
        return $this->status === 'queued' || $this->status === 'running';
    }

    public function label(): string
    {
        return match ($this->target) {
            'python' => 'Translate to Python',
            'php' => 'Translate to PHP',
            default => 'Explain',
        };
    }

    /** @return array<string, int|string|null> */
    public function toArray(): array
    {
        return [
            'id' => $this->id,
            'program_id' => $this->programId,
            'kind' => $this->kind,
            'target' => $this->target,
            'status' => $this->status,
            'error' => $this->error,
            'created_at' => $this->createdAt->format(DATE_ATOM),
            'started_at' => $this->startedAt?->format(DATE_ATOM),
            'finished_at' => $this->finishedAt?->format(DATE_ATOM),
        ];
    }
}
