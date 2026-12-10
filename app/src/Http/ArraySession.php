<?php

declare(strict_types=1);

namespace App\Http;

/** A session kept in memory, for tests and command-line use. */
final class ArraySession implements Session
{
    /** @param array<string, mixed> $data */
    public function __construct(private array $data = [])
    {
    }

    public function get(string $key): mixed
    {
        return $this->data[$key] ?? null;
    }

    public function set(string $key, mixed $value): void
    {
        $this->data[$key] = $value;
    }
}
