<?php

declare(strict_types=1);

namespace App\Model;

use DateTimeImmutable;

final readonly class Project
{
    public function __construct(
        public int $id,
        public string $name,
        public DateTimeImmutable $createdAt,
    ) {
    }
}
