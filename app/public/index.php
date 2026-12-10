<?php

declare(strict_types=1);

/* The single entry point: every request that is not a file in public/ comes here. */

use App\Http\Kernel;
use App\Http\Request;

$kernel = require dirname(__DIR__) . '/src/bootstrap.php';
assert($kernel instanceof Kernel);

$kernel->handle(Request::fromGlobals())->send();
