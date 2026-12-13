<?php

declare(strict_types=1);

namespace App\Model;

use DateTimeImmutable;

/** A copybook of a project: every program in the project can COPY it by name. */
final readonly class Copybook
{
    public function __construct(
        public int $id,
        public int $projectId,
        public string $name,
        public int $loc,
        public string $sourceSha256,
        public DateTimeImmutable $createdAt,
    ) {
    }
}
