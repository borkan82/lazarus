<?php

declare(strict_types=1);

namespace App\Http;

/** One uploaded file, from $_FILES (tests build it directly). */
final readonly class UploadedFile
{
    public function __construct(
        public string $clientName,
        public string $path,
        public int $size,
        public int $error = UPLOAD_ERR_OK,
    ) {
    }

    public function ok(): bool
    {
        return $this->error === UPLOAD_ERR_OK && is_file($this->path);
    }

    public function contents(): string
    {
        $data = file_get_contents($this->path);

        return $data === false ? '' : $data;
    }

    /**
     * $_FILES as field name => list of files; a field sent as name[] gives several.
     *
     * @param array<mixed> $files
     * @return array<string, list<UploadedFile>>
     */
    public static function fromGlobals(array $files): array
    {
        $result = [];
        foreach ($files as $field => $spec) {
            if (!is_string($field) || !is_array($spec)) {
                continue;
            }
            $names = (array) ($spec['name'] ?? []);
            $paths = (array) ($spec['tmp_name'] ?? []);
            $sizes = (array) ($spec['size'] ?? []);
            $errors = (array) ($spec['error'] ?? []);
            foreach ($names as $i => $name) {
                $error = (int) ($errors[$i] ?? UPLOAD_ERR_NO_FILE);
                if ($error === UPLOAD_ERR_NO_FILE) {
                    continue;
                }
                $result[$field][] = new self(
                    is_string($name) ? $name : '',
                    is_string($paths[$i] ?? null) ? $paths[$i] : '',
                    (int) ($sizes[$i] ?? 0),
                    $error,
                );
            }
        }

        return $result;
    }
}
