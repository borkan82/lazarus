<?php

declare(strict_types=1);

namespace App\Service;

use RuntimeException;

/** Input the user can correct; the message is shown to them as it is. */
final class ValidationError extends RuntimeException
{
}
