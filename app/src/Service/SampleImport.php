<?php

declare(strict_types=1);

namespace App\Service;

/** What SampleImporter did with one sample. */
final readonly class SampleImport
{
    /** Stored now, with its test cases. */
    public const IMPORTED = 'imported';
    /** Already in the demo project with the same source: left alone. */
    public const UNCHANGED = 'unchanged';
    /** Already in the demo project with another source: left alone, never overwritten. */
    public const CHANGED = 'changed';

    /** @param self::IMPORTED|self::UNCHANGED|self::CHANGED $status */
    public function __construct(
        public string $name,
        public string $status,
        public int $cases,
        public ?int $programId = null,
    ) {
    }
}
