<?php

declare(strict_types=1);

namespace App\Tests\Http;

use App\Http\Request;
use App\Http\Response;
use App\Http\Router;
use InvalidArgumentException;
use PHPUnit\Framework\TestCase;

final class RouterTest extends TestCase
{
    private Router $router;

    protected function setUp(): void
    {
        $this->router = new Router();
        $this->router->get('/', static fn (): Response => Response::text('home'));
        $this->router->get(
            '/programs/{id}/runs/{run}',
            static fn (Request $r, array $p): Response => Response::json($p),
        );
        $this->router->post('/programs/{id}/runs/{run}', static fn (): Response => Response::text('posted'));
    }

    public function testMatchesPlaceholdersAndDecodesThem(): void
    {
        $response = $this->router->dispatch(new Request('GET', '/programs/7/runs/a%20b'));
        self::assertSame(200, $response->status);
        self::assertSame('{"id":"7","run":"a b"}', $response->body);
    }

    public function testMethodDecidesBetweenRoutesOnTheSamePath(): void
    {
        self::assertSame('posted', $this->router->dispatch(new Request('POST', '/programs/1/runs/2'))->body);
    }

    public function testHeadIsServedByGet(): void
    {
        self::assertSame('home', $this->router->dispatch(new Request('HEAD', '/'))->body);
    }

    public function testUnknownPathIs404TextOutsideTheApiAndJsonInside(): void
    {
        $page = $this->router->dispatch(new Request('GET', '/nope'));
        self::assertSame(404, $page->status);
        self::assertSame('text/plain; charset=utf-8', $page->headers['Content-Type']);

        $api = $this->router->dispatch(new Request('GET', '/api/nope'));
        self::assertSame(404, $api->status);
        self::assertSame('{"error":"Not found"}', $api->body);
    }

    public function testWrongMethodIs405WithAllow(): void
    {
        $response = $this->router->dispatch(new Request('DELETE', '/programs/1/runs/2'));
        self::assertSame(405, $response->status);
        self::assertSame('GET, POST', $response->headers['Allow']);
    }

    public function testAPlaceholderNeverSpansSegments(): void
    {
        self::assertSame(404, $this->router->dispatch(new Request('GET', '/programs/1/2/runs/3'))->status);
    }

    public function testRejectsBadPatterns(): void
    {
        $this->expectException(InvalidArgumentException::class);
        $this->router->get('/programs/{id', static fn (): Response => Response::text(''));
    }
}
