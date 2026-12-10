<?php

declare(strict_types=1);

namespace App\Http;

use Closure;
use InvalidArgumentException;

/**
 * Maps method + path to a handler. A pattern such as /programs/{id} matches one
 * path segment per placeholder; the handler gets the request and the
 * placeholder values. HEAD is served by the GET route.
 */
final class Router
{
    /** @var list<array{method: string, regex: string, handler: Closure(Request, array<string, string>): Response}> */
    private array $routes = [];

    /** @param Closure(Request, array<string, string>): Response $handler */
    public function get(string $pattern, Closure $handler): void
    {
        $this->add('GET', $pattern, $handler);
    }

    /** @param Closure(Request, array<string, string>): Response $handler */
    public function post(string $pattern, Closure $handler): void
    {
        $this->add('POST', $pattern, $handler);
    }

    /** @param Closure(Request, array<string, string>): Response $handler */
    public function add(string $method, string $pattern, Closure $handler): void
    {
        if (!preg_match('#^(/|(/([a-z0-9-]+|\{[a-z_]+\}))+)$#', $pattern)) {
            throw new InvalidArgumentException("Bad route pattern: {$pattern}");
        }
        $regex = '#^' . preg_replace('#\{([a-z_]+)\}#', '(?P<$1>[^/]+)', $pattern) . '$#';
        $this->routes[] = ['method' => strtoupper($method), 'regex' => $regex, 'handler' => $handler];
    }

    public function dispatch(Request $request): Response
    {
        $method = $request->method === 'HEAD' ? 'GET' : $request->method;
        $allowed = [];
        foreach ($this->routes as $route) {
            if (!preg_match($route['regex'], $request->path, $match)) {
                continue;
            }
            if ($route['method'] !== $method) {
                $allowed[] = $route['method'];
                continue;
            }
            $params = array_filter($match, 'is_string', ARRAY_FILTER_USE_KEY);

            return ($route['handler'])($request, array_map('rawurldecode', $params));
        }
        if ($allowed !== []) {
            return self::error($request, 405, 'Method not allowed')
                ->withHeader('Allow', implode(', ', array_unique($allowed)));
        }

        return self::error($request, 404, 'Not found');
    }

    /** A plain error answer: JSON under /api/, text elsewhere. */
    public static function error(Request $request, int $status, string $message): Response
    {
        return $request->wantsJson()
            ? Response::json(['error' => $message], $status)
            : Response::text($message, $status);
    }
}
