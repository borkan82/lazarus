<?php

declare(strict_types=1);

namespace App\Controller\Api;

use App\Http\Request;
use App\Http\Response;
use App\Service\EngineClient;
use App\Service\EngineUnavailable;

/**
 * GET /api/ollama: is Ollama up, and has it pulled the model translations
 * use? Asked through engine-api, which reaches Ollama the way the worker
 * does and reads the same OLLAMA_MODEL. Always 200: the answer is a report,
 * its "state" says what is wrong.
 */
final readonly class OllamaController
{
    public function __construct(private EngineClient $engine)
    {
    }

    /** @param array<string, string> $params */
    public function show(Request $request, array $params): Response
    {
        try {
            $models = $this->engine->models();
        } catch (EngineUnavailable $error) {
            return self::report(['state' => 'unavailable', 'error' => $error->getMessage()]);
        }

        return self::report([
            'state' => $models->hasDefault() ? 'connected' : 'model-missing',
            'model' => $models->default,
            'models' => $models->models,
        ]);
    }

    /** @param array<string, mixed> $body */
    private static function report(array $body): Response
    {
        return Response::json($body)->withHeader('Cache-Control', 'no-store');
    }
}
