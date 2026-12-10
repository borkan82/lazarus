<?php

declare(strict_types=1);

namespace App\Tests\Http;

use App\Http\Request;
use App\Http\Response;
use PHPUnit\Framework\TestCase;

final class ResponseTest extends TestCase
{
    public function testJsonKeepsSlashesAndUnicodeReadable(): void
    {
        $response = Response::json(['path' => '/a/b', 'name' => 'Ž'], 201);
        self::assertSame('{"path":"/a/b","name":"Ž"}', $response->body);
        self::assertSame(201, $response->status);
        self::assertSame('application/json', $response->headers['Content-Type']);
    }

    public function testRedirectIsSeeOther(): void
    {
        $response = Response::redirect('/');
        self::assertSame(303, $response->status);
        self::assertSame('/', $response->headers['Location']);
    }

    public function testEveryResponseLimitsScriptsToThisApp(): void
    {
        self::assertStringContainsString("default-src 'self'", Response::SECURITY_HEADERS['Content-Security-Policy']);
    }

    public function testRequestHeadersAndInputs(): void
    {
        $request = new Request('POST', '/api/x', body: ['name' => 'A', 'list' => ['b']], headers: ['X-Thing' => '1']);
        self::assertSame('1', $request->header('x-thing'));
        self::assertSame('A', $request->input('name'));
        self::assertNull($request->input('list'), 'only strings are inputs');
        self::assertTrue($request->wantsJson());
    }

    public function testEscapeHelper(): void
    {
        self::assertSame('&lt;b title=&quot;x&quot;&gt;&amp;&#039;', e('<b title="x">&\''));
        self::assertSame('7', e(7));
        self::assertSame('', e(null));
    }
}
