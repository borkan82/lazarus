<?php

declare(strict_types=1);

namespace App\Service;

use JsonException;

final readonly class HttpEngineClient implements EngineClient
{
    public function __construct(private string $baseUrl, private int $timeoutS = 10)
    {
    }

    public function parse(string $source, array $copybooks = []): ParseResult
    {
        // An object even when empty: the engine expects a name => text map, never a list.
        $request = ['source' => $source, 'copybooks' => (object) $copybooks];

        return ParseResult::fromArray($this->call('/parse', $request));
    }

    public function runtime(string $target): Runtime
    {
        if (preg_match('/^[a-z]+$/', $target) !== 1) {
            throw new EngineUnavailable("No such target: {$target}.");
        }

        return Runtime::fromArray($this->call('/runtime/' . $target));
    }

    public function models(): OllamaModels
    {
        return OllamaModels::fromArray($this->call('/models'));
    }

    /**
     * GET $path, or POST $request as JSON, and return the JSON object answered.
     *
     * @param array<string, mixed>|null $request
     * @return array<mixed>
     * @throws EngineUnavailable
     */
    private function call(string $path, ?array $request = null): array
    {
        $curl = curl_init($this->baseUrl . $path);
        if ($curl === false) {
            throw new EngineUnavailable('Could not start an HTTP request to the engine API.');
        }
        $options = [
            CURLOPT_HTTPHEADER => ['Content-Type: application/json', 'Accept: application/json'],
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_CONNECTTIMEOUT => 3,
            CURLOPT_TIMEOUT => $this->timeoutS,
            CURLOPT_PROTOCOLS => CURLPROTO_HTTP | CURLPROTO_HTTPS,
        ];
        if ($request !== null) {
            $options[CURLOPT_POST] = true;
            $options[CURLOPT_POSTFIELDS] = json_encode($request, JSON_THROW_ON_ERROR);
        }
        curl_setopt_array($curl, $options);
        $body = curl_exec($curl);
        $status = (int) curl_getinfo($curl, CURLINFO_RESPONSE_CODE);
        $error = curl_error($curl);
        curl_close($curl);

        if (!is_string($body)) {
            throw new EngineUnavailable("The engine API is not reachable ({$error}).");
        }
        if ($status !== 200) {
            // FastAPI puts the reason in "detail", e.g. why Ollama could not be reached.
            $detail = json_decode($body, true);
            $reason = is_array($detail) && is_string($detail['detail'] ?? null) ? ': ' . $detail['detail'] : '';
            throw new EngineUnavailable("The engine API answered HTTP {$status}{$reason}.");
        }
        try {
            $data = json_decode($body, true, 16, JSON_THROW_ON_ERROR);
        } catch (JsonException) {
            throw new EngineUnavailable('The engine API did not answer JSON.');
        }
        if (!is_array($data)) {
            throw new EngineUnavailable('The engine API did not answer a JSON object.');
        }

        return $data;
    }
}
