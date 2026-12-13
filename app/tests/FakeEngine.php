<?php

declare(strict_types=1);

namespace App\Tests;

use App\Service\EngineClient;
use App\Service\EngineUnavailable;
use App\Service\OllamaModels;
use App\Service\ParseResult;
use App\Service\Runtime;

/** The engine API, without HTTP. */
final class FakeEngine implements EngineClient
{
    /** @var list<string> */
    public array $parsed = [];
    /** @var list<array<string, string>> the copybooks given with each parse */
    public array $copybooks = [];

    /** @param array<string, string> $runtimes target => runtime source; a fixed text by default */
    public function __construct(
        public ?ParseResult $result = null,
        public bool $down = false,
        public array $runtimes = [],
        public ?OllamaModels $models = null,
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

    public function runtime(string $target): Runtime
    {
        if ($this->down) {
            throw new EngineUnavailable('The engine API is not reachable (connection refused).');
        }
        $name = 'cobol_runtime.' . ($target === 'python' ? 'py' : $target);
        $source = $this->runtimes[$target] ?? "# runtime for {$target}\n";

        return new Runtime($target, $name, hash('sha256', $source), $source);
    }

    public function models(): OllamaModels
    {
        if ($this->down) {
            throw new EngineUnavailable('The engine API is not reachable (connection refused).');
        }

        return $this->models ?? new OllamaModels(['qwen2.5-coder:3b'], 'qwen2.5-coder:3b');
    }
}
