<?php

declare(strict_types=1);

namespace App\Model;

use DateTimeImmutable;

final readonly class Program
{
    public function __construct(
        public int $id,
        public int $projectId,
        public string $name,
        public string $source,
        public int $loc,
        public int $testCases,
        public DateTimeImmutable $createdAt,
    ) {
    }
}
