<?php

declare(strict_types=1);

namespace App\Model;

final readonly class TestRun
{
    public function __construct(
        public string $caseName,
        public bool $passed,
        public string $reference,
        public string $actualOutput,
        public string $stderr,
        public string $diff,
        public int $durationMs,
    ) {
    }

    /** @return array<string, bool|int|string> outputs as text, each invalid UTF-8 byte replaced by "?" */
    public function toArray(): array
    {
        return [
            'case' => $this->caseName,
            'passed' => $this->passed,
            'reference' => mb_scrub($this->reference, 'UTF-8'),
            'actual_output' => mb_scrub($this->actualOutput, 'UTF-8'),
            'stderr' => $this->stderr,
            'diff' => $this->diff,
            'duration_ms' => $this->durationMs,
        ];
    }
}
