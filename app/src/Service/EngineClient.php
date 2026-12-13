<?php

declare(strict_types=1);

namespace App\Service;

/** The internal engine API (engine-api): rule checks only, no model and no sandbox. */
interface EngineClient
{
    /**
     * Parses a program with the same rules the worker uses.
     *
     * @param array<string, string> $copybooks name => text: the copybooks the program may COPY
     * @throws EngineUnavailable when the engine API cannot be reached or answers badly
     */
    public function parse(string $source, array $copybooks = []): ParseResult;

    /**
     * The runtime file translations to $target run with, for the zip export.
     *
     * @throws EngineUnavailable when the engine API cannot be reached or answers badly
     */
    public function runtime(string $target): Runtime;

    /**
     * The models Ollama has pulled and the one translations use, for the status pill.
     *
     * @throws EngineUnavailable when the engine API or Ollama cannot be reached or answers badly
     */
    public function models(): OllamaModels;
}
