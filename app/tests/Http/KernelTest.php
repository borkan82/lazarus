<?php

declare(strict_types=1);

namespace App\Tests\Http;

use App\Http\ArraySession;
use App\Http\Csrf;
use App\Http\Kernel;
use App\Http\Request;
use App\Http\Response;
use App\Http\Router;
use PHPUnit\Framework\TestCase;
use RuntimeException;

final class KernelTest extends TestCase
{
    private Csrf $csrf;
    /** @var list<string> */
    private array $logged = [];
    private Kernel $kernel;

    protected function setUp(): void
    {
        $this->csrf = new Csrf(new ArraySession());
        $router = new Router();
        $router->get('/', static fn (): Response => Response::text('page'));
        $router->post('/things', static fn (): Response => Response::text('created', 201));
        $router->post('/api/things', static fn (): Response => Response::json(['ok' => true]));
        $router->get('/boom', static fn (): Response => throw new RuntimeException('secret detail'));
        $this->kernel = new Kernel($router, $this->csrf, function (string $message): void {
            $this->logged[] = $message;
        });
    }

    public function testGetNeedsNoToken(): void
    {
        self::assertSame('page', $this->kernel->handle(new Request('GET', '/'))->body);
    }

    public function testPostWithoutOrWithAWrongTokenIsRefused(): void
    {
        $this->csrf->token();
        self::assertSame(403, $this->kernel->handle(new Request('POST', '/things'))->status);
        $wrong = new Request('POST', '/things', body: ['_csrf' => 'forged']);
        self::assertSame(403, $this->kernel->handle($wrong)->status);
    }

    public function testPostWithTheFormFieldOrTheHeaderPasses(): void
    {
        $token = $this->csrf->token();
        $form = new Request('POST', '/things', body: ['_csrf' => $token]);
        self::assertSame(201, $this->kernel->handle($form)->status);
        $api = new Request('POST', '/api/things', headers: ['X-CSRF-Token' => $token]);
        self::assertSame('{"ok":true}', $this->kernel->handle($api)->body);
    }

    public function testARefusedApiCallAnswersJson(): void
    {
        $response = $this->kernel->handle(new Request('POST', '/api/things'));
        self::assertSame(403, $response->status);
        self::assertStringStartsWith('{"error":', $response->body);
    }

    public function testErrorsAreLoggedAndNotShown(): void
    {
        $response = $this->kernel->handle(new Request('GET', '/boom'));
        self::assertSame(500, $response->status);
        self::assertStringNotContainsString('secret detail', $response->body);
        self::assertCount(1, $this->logged);
        self::assertStringContainsString('secret detail', $this->logged[0]);
    }
}
