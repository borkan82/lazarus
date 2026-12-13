<?php

declare(strict_types=1);

namespace App\Service;

/** What engine-api's POST /parse says about a program. */
final readonly class ParseResult
{
    /**
     * @param list<string> $paragraphs
     * @param list<string> $copybooks the copybooks the program COPYs
     */
    public function __construct(
        public bool $supported,
        public ?string $error = null,
        public ?string $programId = null,
        public array $paragraphs = [],
        public int $dataItems = 0,
        public array $copybooks = [],
    ) {
    }

    /**
     * @param array<mixed> $data the decoded JSON answer
     * @throws EngineUnavailable when it does not have the expected shape
     */
    public static function fromArray(array $data): self
    {
        if (!is_bool($data['supported'] ?? null)) {
            throw new EngineUnavailable('The engine API gave an answer without "supported".');
        }
        $paragraphs = is_array($data['paragraphs'] ?? null) ? $data['paragraphs'] : [];
        $copybooks = is_array($data['copybooks'] ?? null) ? $data['copybooks'] : [];

        return new self(
            $data['supported'],
            is_string($data['error'] ?? null) ? $data['error'] : null,
            is_string($data['program_id'] ?? null) ? $data['program_id'] : null,
            array_values(array_filter($paragraphs, 'is_string')),
            is_int($data['data_items'] ?? null) ? $data['data_items'] : 0,
            array_values(array_filter($copybooks, 'is_string')),
        );
    }
}
