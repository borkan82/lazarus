<?php

declare(strict_types=1);

namespace App\Model;

use DateTimeImmutable;

final readonly class Explanation
{
    /**
     * @param array<string, string> $paragraphs paragraph name => summary
     * @param list<string> $problems what the rule checks found
     */
    public function __construct(
        public int $id,
        public string $model,
        public int $promptVersion,
        public string $status,
        public string $summary,
        public array $paragraphs,
        public array $problems,
        public DateTimeImmutable $createdAt,
    ) {
    }

    public function passedChecks(): bool
    {
        return $this->status === 'passed_checks';
    }

    /**
     * The paragraphs in source order (jsonb does not keep key order): each
     * one where its header line ("NAME." in area A) stands, unknown ones last.
     *
     * @return array<string, string>
     */
    public function paragraphsInOrder(string $source): array
    {
        $position = [];
        foreach (array_keys($this->paragraphs) as $name) {
            $found = preg_match(
                '/^.{6}[ D]? {0,3}' . preg_quote((string) $name, '/') . '\s*\./mi',
                $source,
                $match,
                PREG_OFFSET_CAPTURE,
            );
            $position[$name] = $found === 1 ? $match[0][1] : PHP_INT_MAX;
        }
        $ordered = $this->paragraphs;
        uksort($ordered, static fn (string|int $a, string|int $b): int => [$position[$a], $a] <=> [$position[$b], $b]);

        return $ordered;
    }

    /** @return array<string, mixed> */
    public function toArray(string $source = ''): array
    {
        return [
            'id' => $this->id,
            'model' => $this->model,
            'prompt_version' => $this->promptVersion,
            'status' => $this->status,
            'summary' => $this->summary,
            'paragraphs' => $source === '' ? $this->paragraphs : $this->paragraphsInOrder($source),
            'problems' => $this->problems,
            'created_at' => $this->createdAt->format(DATE_ATOM),
        ];
    }
}
