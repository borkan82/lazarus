<?php

declare(strict_types=1);

namespace App\Service;

/** What engine-api GET /models answers: the models Ollama has pulled, and the one the worker uses. */
final readonly class OllamaModels
{
    /** @param list<string> $models */
    public function __construct(public array $models, public string $default)
    {
    }

    /**
     * @param array<mixed> $data
     * @throws EngineUnavailable when the answer does not have that shape
     */
    public static function fromArray(array $data): self
    {
        $models = $data['models'] ?? null;
        $default = $data['default'] ?? null;
        if (!is_array($models) || !array_is_list($models) || !is_string($default) || $default === '') {
            throw new EngineUnavailable('The engine API answered /models without a model list.');
        }
        $names = [];
        foreach ($models as $model) {
            if (!is_string($model)) {
                throw new EngineUnavailable('The engine API answered /models without a model list.');
            }
            $names[] = $model;
        }

        return new self($names, $default);
    }

    /** Ollama names an untagged model "name:latest". */
    public function hasDefault(): bool
    {
        $wanted = str_contains($this->default, ':') ? $this->default : $this->default . ':latest';

        return in_array($wanted, $this->models, true);
    }
}
