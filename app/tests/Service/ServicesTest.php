<?php

declare(strict_types=1);

namespace App\Tests\Service;

use App\Config;
use App\Service\EngineUnavailable;
use App\Service\HttpEngineClient;
use App\Service\RedisJobQueue;
use App\Tests\Uploads;
use PHPUnit\Framework\TestCase;
use Predis\Client;
use Throwable;

/**
 * The real Redis and engine-api of `make up` (the app container reaches
 * them by service name). Skipped when they are not running.
 */
final class ServicesTest extends TestCase
{
    public function testRedisQueuePushesOnTheLeftAsTheWorkerExpects(): void
    {
        $config = Config::fromEnvironment(getenv());
        $redis = new Client(['host' => $config->redisHost, 'port' => $config->redisPort, 'timeout' => 1.0]);
        try {
            $redis->ping();
        } catch (Throwable $error) {
            self::markTestSkipped('Redis is not reachable: ' . $error->getMessage());
        }
        $queue = new RedisJobQueue($redis, 'test-' . bin2hex(random_bytes(6)));
        try {
            $queue->push(1);
            $queue->push(2);
            self::assertStringEndsWith(':jobs', $queue->key());
            // The worker takes from the right: 1 first.
            self::assertSame(['2', '1'], $redis->lrange($queue->key(), 0, -1));
        } finally {
            $redis->del([$queue->key()]);
        }
    }

    public function testEngineApiParsesWithTheWorkersRules(): void
    {
        $engine = new HttpEngineClient(Config::fromEnvironment(getenv())->engineApiUrl, 5);
        try {
            $result = $engine->parse(Uploads::HELLO);
        } catch (EngineUnavailable $error) {
            self::markTestSkipped($error->getMessage());
        }
        self::assertTrue($result->supported, (string) $result->error);
        self::assertSame('HELLO', $result->programId);
        self::assertSame(['MAIN-PARA'], $result->paragraphs);

        $copied = str_replace('       01 WS-NAME PIC X(10).', '           COPY name-rec.', Uploads::HELLO);
        self::assertStringContainsString('COPY name-rec.', $copied);
        $withCopybook = $engine->parse($copied, ['NAME-REC' => "       01 WS-NAME PIC X(10).\n"]);
        self::assertTrue($withCopybook->supported, (string) $withCopybook->error);
        self::assertSame(['name-rec'], $withCopybook->copybooks);
        $missing = $engine->parse($copied);
        self::assertFalse($missing->supported);
        self::assertStringContainsString('copybook name-rec not found', (string) $missing->error);

        $packed = str_replace('PIC X(10).', 'PIC S9(5) COMP-3.', Uploads::HELLO);
        $refused = $engine->parse($packed);
        self::assertFalse($refused->supported);
        self::assertNotEmpty($refused->error);
    }

    public function testEngineApiListsTheModels(): void
    {
        $engine = new HttpEngineClient(Config::fromEnvironment(getenv())->engineApiUrl, 5);
        try {
            $engine->parse(Uploads::HELLO);
        } catch (EngineUnavailable $error) {
            self::markTestSkipped($error->getMessage());
        }
        try {
            $models = $engine->models();
        } catch (EngineUnavailable $error) {
            // engine-api is up but Ollama is not (as in CI): it says why.
            self::assertStringContainsString('answered HTTP 502: ', $error->getMessage());

            return;
        }
        self::assertNotSame('', $models->default, 'fromArray checked the shape of the answer');
    }

    public function testAnUnreachableEngineIsEngineUnavailable(): void
    {
        $this->expectException(EngineUnavailable::class);
        $this->expectExceptionMessage('not reachable');
        (new HttpEngineClient('http://127.0.0.1:9', 2))->parse('x');
    }
}
