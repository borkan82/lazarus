<?php

declare(strict_types=1);

namespace App\Service;

use Predis\ClientInterface;

/**
 * LPUSH <prefix>:jobs <id>. The worker takes ids from the other end
 * (BLMOVE RIGHT LEFT into <prefix>:jobs:working), so jobs run in order.
 */
final readonly class RedisJobQueue implements JobQueue
{
    public function __construct(private ClientInterface $redis, private string $prefix = 'cobol')
    {
    }

    public function key(): string
    {
        return $this->prefix . ':jobs';
    }

    public function push(int $jobId): void
    {
        $this->redis->lpush($this->key(), [(string) $jobId]);
    }
}
