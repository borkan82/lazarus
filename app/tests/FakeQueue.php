<?php

declare(strict_types=1);

namespace App\Tests;

use App\Service\JobQueue;
use RuntimeException;

/** Records pushed job ids, or fails like an unreachable Redis. */
final class FakeQueue implements JobQueue
{
    /** @var list<int> */
    public array $pushed = [];

    public function __construct(public bool $down = false)
    {
    }

    public function push(int $jobId): void
    {
        if ($this->down) {
            throw new RuntimeException('Connection refused [tcp://redis:6379]');
        }
        $this->pushed[] = $jobId;
    }
}
