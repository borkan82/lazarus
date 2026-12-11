<?php

declare(strict_types=1);

namespace App\Controller;

/** Route placeholders that must be positive ids. */
final class Ids
{
    /** @param array<string, string> $params */
    public static function from(array $params, string $key = 'id'): ?int
    {
        $value = $params[$key] ?? '';
        if (!preg_match('/^[1-9][0-9]{0,17}$/', $value)) {
            return null;
        }

        return (int) $value;
    }
}
