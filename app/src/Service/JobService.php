<?php

declare(strict_types=1);

namespace App\Service;

use App\Model\Job;
use App\Repository\JobRepository;
use Closure;
use Throwable;

/**
 * Queue protocol: insert the job row (status queued), then push its id to
 * Redis. PostgreSQL holds the status; the worker updates it.
 */
final readonly class JobService
{
    public const QUEUE_DOWN = 'The job queue (Redis) could not be reached, so this job was never queued.'
        . ' Start it with make up and queue the job again.';

    /** @var Closure(string): void */
    private Closure $log;

    /** @param (Closure(string): void)|null $log */
    public function __construct(private JobRepository $jobs, private JobQueue $queue, ?Closure $log = null)
    {
        $this->log = $log ?? static function (string $message): void {
            error_log($message);
        };
    }

    /**
     * Queues a job, or gives back the one of the same kind and target that is
     * still queued or running.
     *
     * @throws ValidationError for an unknown kind or target
     */
    public function queue(int $programId, string $kind, ?string $target): Job
    {
        if (!in_array($kind, Job::KINDS, true)) {
            throw new ValidationError('The kind of job must be ' . implode(' or ', Job::KINDS) . '.');
        }
        if ($kind === 'translate' && !in_array($target, Job::TARGETS, true)) {
            throw new ValidationError('A translation needs a target: ' . implode(' or ', Job::TARGETS) . '.');
        }
        if ($kind === 'explain') {
            $target = null;
        }
        $active = $this->jobs->findActive($programId, $kind, $target);
        if ($active !== null) {
            return $active;
        }
        $job = $this->jobs->create($programId, $kind, $target);
        try {
            $this->queue->push($job->id);
        } catch (Throwable $error) {
            ($this->log)("job {$job->id}: push failed: {$error->getMessage()}");
            $this->jobs->fail($job->id, self::QUEUE_DOWN);

            return $this->jobs->find($job->id) ?? $job;
        }

        return $job;
    }

    /**
     * A form or API task name: explain, python or php.
     *
     * @return array{string, ?string} kind and target
     * @throws ValidationError
     */
    public static function task(string $task): array
    {
        return match ($task) {
            'explain' => ['explain', null],
            'python', 'php' => ['translate', $task],
            default => throw new ValidationError('Unknown task. Choose explain, python or php.'),
        };
    }
}
