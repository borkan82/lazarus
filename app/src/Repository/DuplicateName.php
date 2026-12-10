<?php

declare(strict_types=1);

namespace App\Repository;

use RuntimeException;
use Throwable;

final class DuplicateName extends RuntimeException
{
    public function __construct(public readonly string $name, ?Throwable $previous = null)
    {
        parent::__construct("The name {$name} is already taken.", 0, $previous);
    }
}
