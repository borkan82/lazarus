<?php

declare(strict_types=1);

namespace App\Http;

/**
 * One random token per session. Forms send it in the field FIELD, fetch()
 * calls in the HEADER; every state-changing request must carry it.
 */
final class Csrf
{
    public const FIELD = '_csrf';
    public const HEADER = 'X-CSRF-Token';
    private const KEY = 'csrf_token';

    public function __construct(private readonly Session $session)
    {
    }

    public function token(): string
    {
        $token = $this->session->get(self::KEY);
        if (!is_string($token) || $token === '') {
            $token = bin2hex(random_bytes(32));
            $this->session->set(self::KEY, $token);
        }

        return $token;
    }

    public function valid(?string $given): bool
    {
        $token = $this->session->get(self::KEY);

        return is_string($token) && $token !== '' && $given !== null && hash_equals($token, $given);
    }

    public function validFor(Request $request): bool
    {
        return $this->valid($request->input(self::FIELD) ?? $request->header(self::HEADER));
    }
}
