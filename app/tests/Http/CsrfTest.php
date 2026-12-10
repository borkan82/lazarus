<?php

declare(strict_types=1);

namespace App\Tests\Http;

use App\Http\ArraySession;
use App\Http\Csrf;
use PHPUnit\Framework\TestCase;

final class CsrfTest extends TestCase
{
    public function testTheTokenIsRandomAndStaysTheSameForTheSession(): void
    {
        $csrf = new Csrf(new ArraySession());
        $token = $csrf->token();
        self::assertMatchesRegularExpression('/^[0-9a-f]{64}$/', $token);
        self::assertSame($token, $csrf->token());
        self::assertNotSame($token, (new Csrf(new ArraySession()))->token());
    }

    public function testOnlyTheSessionTokenIsValid(): void
    {
        $csrf = new Csrf(new ArraySession());
        self::assertFalse($csrf->valid('anything'), 'no token issued yet');
        $token = $csrf->token();
        self::assertTrue($csrf->valid($token));
        self::assertFalse($csrf->valid(null));
        self::assertFalse($csrf->valid(''));
        self::assertFalse($csrf->valid(strtoupper($token)));
    }
}
