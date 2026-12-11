<?php

declare(strict_types=1);

namespace App\Http;

final readonly class Request
{
    /** @var array<string, string> header names in lower case */
    public array $headers;

    /**
     * @param array<string, mixed> $query
     * @param array<string, mixed> $body  form fields, or the decoded JSON object
     * @param array<string, string> $headers
     * @param array<string, list<UploadedFile>> $files
     */
    public function __construct(
        public string $method,
        public string $path,
        public array $query = [],
        public array $body = [],
        array $headers = [],
        public array $files = [],
    ) {
        $this->headers = array_change_key_case($headers, CASE_LOWER);
    }

    public static function fromGlobals(): self
    {
        $method = strtoupper(is_string($_SERVER['REQUEST_METHOD'] ?? null) ? $_SERVER['REQUEST_METHOD'] : 'GET');
        $uri = is_string($_SERVER['REQUEST_URI'] ?? null) ? $_SERVER['REQUEST_URI'] : '/';
        $path = parse_url($uri, PHP_URL_PATH);

        $headers = [];
        foreach ($_SERVER as $key => $value) {
            if (is_string($key) && is_string($value) && str_starts_with($key, 'HTTP_')) {
                $headers[str_replace('_', '-', substr($key, 5))] = $value;
            }
        }
        foreach (['CONTENT_TYPE' => 'content-type', 'CONTENT_LENGTH' => 'content-length'] as $key => $name) {
            if (is_string($_SERVER[$key] ?? null)) {
                $headers[$name] = $_SERVER[$key];
            }
        }

        $body = $_POST;
        if (str_starts_with(strtolower($headers['content-type'] ?? ''), 'application/json')) {
            $decoded = json_decode((string) file_get_contents('php://input'), true);
            $body = is_array($decoded) ? $decoded : [];
        }

        /** @var array<string, mixed> $query */
        $query = $_GET;
        /** @var array<string, mixed> $body */
        return new self(
            $method,
            is_string($path) && $path !== '' ? $path : '/',
            $query,
            $body,
            $headers,
            UploadedFile::fromGlobals($_FILES),
        );
    }

    /** A form or JSON field as a string, or null when it is missing or not a string. */
    public function input(string $key): ?string
    {
        $value = $this->body[$key] ?? null;

        return is_string($value) ? $value : null;
    }

    /** @return list<UploadedFile> */
    public function files(string $field): array
    {
        return $this->files[$field] ?? [];
    }

    public function header(string $name): ?string
    {
        return $this->headers[strtolower($name)] ?? null;
    }

    public function wantsJson(): bool
    {
        return str_starts_with($this->path, '/api/');
    }
}
