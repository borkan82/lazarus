<?php

declare(strict_types=1);

namespace App;

use PDO;

/**
 * The PDO connection, opened on first use so that a page that needs no data
 * (or the error page) still works while the database is down.
 */
final class Database
{
    /** @param PDO|null $pdo an open connection to use instead (tests) */
    public function __construct(private readonly Config $config, private ?PDO $pdo = null)
    {
    }

    public function pdo(): PDO
    {
        return $this->pdo ??= self::connect($this->config);
    }

    /**
     * The bytes of a bytea column: pdo_pgsql gives a stream, or a string when
     * the value came through a text conversion.
     */
    public static function bytes(mixed $column): string
    {
        if (is_resource($column)) {
            return (string) stream_get_contents($column);
        }

        return is_string($column) ? $column : '';
    }

    public static function connect(Config $config): PDO
    {
        return new PDO($config->dsn(), $config->dbUser, $config->dbPassword, [
            PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
            PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
            PDO::ATTR_EMULATE_PREPARES => false,
        ]);
    }
}
