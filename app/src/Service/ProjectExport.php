<?php

declare(strict_types=1);

namespace App\Service;

/** A project's zip export, ready to download. */
final readonly class ProjectExport
{
    public function __construct(
        public string $fileName,
        public string $bytes,
    ) {
    }
}
