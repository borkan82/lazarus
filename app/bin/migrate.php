<?php

declare(strict_types=1);

/*
 * Applies the pending migrations in migrations/ in order: php bin/migrate.php
 * (make migrate runs it in the app container).
 */

use App\Config;
use App\Database;
use App\Migrator;

require dirname(__DIR__) . '/vendor/autoload.php';

$pdo = Database::connect(Config::fromEnvironment(getenv()));
$applied = (new Migrator($pdo, dirname(__DIR__) . '/migrations'))->migrate();

echo $applied === []
    ? "Database is up to date.\n"
    : 'Applied: ' . implode(', ', $applied) . "\n";
