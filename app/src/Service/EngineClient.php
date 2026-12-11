<?php

declare(strict_types=1);

namespace App\Service;

/** The internal engine API (engine-api): rule checks only, no model and no sandbox. */
interface EngineClient
{
    /**
     * Parses a program with the same rules the worker uses.
     *
     * @throws EngineUnavailable when the engine API cannot be reached or answers badly
     */
    public function parse(string $source): ParseResult;
}
