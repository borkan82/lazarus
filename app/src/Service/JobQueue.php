<?php

declare(strict_types=1);

namespace App\Service;

/** Where the app hands job ids to the worker (engine/src/engine/jobs/queue.py). */
interface JobQueue
{
    /** @throws \Throwable when the queue cannot be reached */
    public function push(int $jobId): void;
}
