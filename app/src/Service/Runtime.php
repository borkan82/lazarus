<?php

declare(strict_types=1);

namespace App\Service;

/** The runtime file a translation runs with (cobol_runtime.py / .php), as the engine has it now. */
final readonly class Runtime
{
    public function __construct(
        public string $target,
        public string $fileName,
        public string $sha256,
        public string $source,
    ) {
    }

    /**
     * @param array<mixed> $data the JSON of engine-api GET /runtime/{target}
     * @throws EngineUnavailable when the answer is not a runtime file
     */
    public static function fromArray(array $data): self
    {
        $target = $data['target'] ?? null;
        $fileName = $data['file_name'] ?? null;
        $sha256 = $data['sha256'] ?? null;
        $source = $data['source'] ?? null;
        if (
            !is_string($target) || !is_string($fileName) || !is_string($sha256) || !is_string($source)
            || preg_match('/^cobol_runtime\.(py|php)$/', $fileName) !== 1
            || !hash_equals($sha256, hash('sha256', $source))
        ) {
            throw new EngineUnavailable('The engine API answered a malformed runtime file.');
        }

        return new self($target, $fileName, $sha256, $source);
    }
}
