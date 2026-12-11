<?php

declare(strict_types=1);

namespace App\Http;

use Closure;
use Throwable;

/**
 * Turns a request into a response: checks the CSRF token of every
 * state-changing request, dispatches, and hides internal errors from the
 * client (they go to the log).
 */
final class Kernel
{
    private const STATE_CHANGING = ['POST', 'PUT', 'PATCH', 'DELETE'];

    /** @var Closure(string): void */
    private Closure $log;

    /** @param (Closure(string): void)|null $log */
    public function __construct(
        private readonly Router $router,
        private readonly Csrf $csrf,
        ?Closure $log = null,
    ) {
        $this->log = $log ?? static function (string $message): void {
            error_log($message);
        };
    }

    public function handle(Request $request): Response
    {
        if (self::bodyDropped($request)) {
            return Router::error($request, 413, 'The upload is too large (2 MB at most in all).');
        }
        if (in_array($request->method, self::STATE_CHANGING, true) && !$this->csrf->validFor($request)) {
            return Router::error($request, 403, 'Missing or invalid CSRF token. Reload the page and try again.');
        }
        try {
            return $this->router->dispatch($request);
        } catch (Throwable $error) {
            ($this->log)((string) $error);

            return Router::error($request, 500, 'Internal error. The details are in the server log.');
        }
    }

    /** PHP drops the whole form, the token included, when a POST is over post_max_size. */
    private static function bodyDropped(Request $request): bool
    {
        return $request->method === 'POST'
            && $request->body === []
            && $request->files === []
            && (int) $request->header('content-length') > 0
            && str_starts_with(strtolower($request->header('content-type') ?? ''), 'multipart/form-data');
    }
}
