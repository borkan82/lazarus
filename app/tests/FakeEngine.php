<?php

declare(strict_types=1);

namespace App\Tests;

use App\Service\EngineClient;
use App\Service\EngineUnavailable;
use App\Service\ParseResult;

/** The engine API, without HTTP. */
final class FakeEngine implements EngineClient
{
    /** @var list<string> */
    public array $parsed = [];
    /** @var list<array<string, string>> the copybooks given with each parse */
    public array $copybooks = [];

    public function __construct(
        public ?ParseResult $result = null,
        public bool $down = false,
    ) {
    }

    public function parse(string $source, array $copybooks = []): ParseResult
    {
        if ($this->down) {
            throw new EngineUnavailable('The engine API is not reachable (connection refused).');
        }
        $this->parsed[] = $source;
        $this->copybooks[] = $copybooks;

        return $this->result ?? new ParseResult(true, programId: 'HELLO', paragraphs: ['MAIN-PARA']);
    }
}
