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
        $curl = curl_init($this->baseUrl . '/parse');
        if ($curl === false) {
            throw new EngineUnavailable('Could not start an HTTP request to the engine API.');
        }
        // An object even when empty: the engine expects a name => text map, never a list.
        $request = ['source' => $source, 'copybooks' => (object) $copybooks];
        curl_setopt_array($curl, [
            CURLOPT_POST => true,
            CURLOPT_POSTFIELDS => json_encode($request, JSON_THROW_ON_ERROR),
            CURLOPT_HTTPHEADER => ['Content-Type: application/json', 'Accept: application/json'],
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_CONNECTTIMEOUT => 3,
            CURLOPT_TIMEOUT => $this->timeoutS,
            CURLOPT_PROTOCOLS => CURLPROTO_HTTP | CURLPROTO_HTTPS,
        ]);
        $body = curl_exec($curl);
        $status = (int) curl_getinfo($curl, CURLINFO_RESPONSE_CODE);
        $error = curl_error($curl);
        curl_close($curl);

        if (!is_string($body)) {
            throw new EngineUnavailable("The engine API is not reachable ({$error}).");
        }
        if ($status !== 200) {
            throw new EngineUnavailable("The engine API answered HTTP {$status}.");
        }
        try {
            $data = json_decode($body, true, 16, JSON_THROW_ON_ERROR);
        } catch (JsonException) {
            throw new EngineUnavailable('The engine API did not answer JSON.');
        }
        if (!is_array($data)) {
            throw new EngineUnavailable('The engine API did not answer a JSON object.');
        }

        return ParseResult::fromArray($data);
    }
}
