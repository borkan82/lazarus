<?php

declare(strict_types=1);

namespace App;

/** Settings from the environment (docker-compose.yml sets them for the app container). */
final readonly class Config
{
    public function __construct(
        public string $dbHost,
        public int $dbPort,
        public string $dbName,
        public string $dbUser,
        public string $dbPassword,
        public string $redisHost,
        public int $redisPort,
        public string $engineApiUrl,
    ) {
    }

    /** @param array<string, string> $env */
    public static function fromEnvironment(array $env): self
    {
        return new self(
            dbHost: $env['DB_HOST'] ?? '127.0.0.1',
            dbPort: (int) ($env['DB_PORT'] ?? 5432),
            dbName: $env['DB_NAME'] ?? 'cobol',
            dbUser: $env['DB_USER'] ?? 'cobol',
            dbPassword: $env['DB_PASSWORD'] ?? 'cobol',
            redisHost: $env['REDIS_HOST'] ?? '127.0.0.1',
            redisPort: (int) ($env['REDIS_PORT'] ?? 6379),
            engineApiUrl: rtrim($env['ENGINE_API_URL'] ?? 'http://127.0.0.1:8000', '/'),
        );
    }

    public function dsn(): string
    {
        return sprintf('pgsql:host=%s;port=%d;dbname=%s', $this->dbHost, $this->dbPort, $this->dbName);
    }
}
