<?php

declare(strict_types=1);

namespace App\Tests\Service;

use App\Repository\JobRepository;
use App\Repository\ProgramRepository;
use App\Repository\ProjectRepository;
use App\Service\JobService;
use App\Service\ValidationError;
use App\Tests\DatabaseTestCase;
use App\Tests\FakeQueue;
use App\Tests\Uploads;

final class JobServiceTest extends DatabaseTestCase
{
    private FakeQueue $queue;
    private JobRepository $jobs;
    private JobService $service;
    private int $programId;
    /** @var list<string> */
    private array $logged = [];

    protected function setUp(): void
    {
        parent::setUp();
        $this->queue = new FakeQueue();
        $this->jobs = new JobRepository($this->db);
        $this->service = new JobService($this->jobs, $this->queue, function (string $message): void {
            $this->logged[] = $message;
        });
        $project = (new ProjectRepository($this->db))->create('Demo');
        $this->programId = (new ProgramRepository($this->db))->create(
            $project->id,
            'HELLO',
            Uploads::HELLO,
            [['name' => 'a', 'input' => 'x', 'expected' => null]],
        );
    }

    public function testQueueInsertsTheRowThenPushesItsId(): void
    {
        $job = $this->service->queue($this->programId, 'translate', 'php');
        self::assertSame('queued', $job->status);
        self::assertSame('php', $job->target);
        self::assertSame([$job->id], $this->queue->pushed);
        self::assertSame('queued', $this->jobs->find($job->id)?->status);
    }

    public function testAnActiveJobOfTheSameKindAndTargetIsGivenBack(): void
    {
        $python = $this->service->queue($this->programId, 'translate', 'python');
        self::assertSame($python->id, $this->service->queue($this->programId, 'translate', 'python')->id);
        $php = $this->service->queue($this->programId, 'translate', 'php');
        $explain = $this->service->queue($this->programId, 'explain', 'python');
        self::assertNull($explain->target, 'an explanation has no target');
        self::assertSame($explain->id, $this->service->queue($this->programId, 'explain', null)->id);
        self::assertSame([$python->id, $php->id, $explain->id], $this->queue->pushed);

        $this->pdo->exec("UPDATE job SET status = 'done'");
        $again = $this->service->queue($this->programId, 'translate', 'python');
        self::assertNotSame($python->id, $again->id, 'a finished job does not block a new one');
        self::assertSame(
            [$again->id, $explain->id, $php->id, $python->id],
            array_map(static fn ($job): int => $job->id, $this->jobs->forProgram($this->programId)),
        );
    }

    public function testUnknownKindsAndTargetsAreRefused(): void
    {
        foreach ([['compile', null], ['translate', null], ['translate', 'java']] as [$kind, $target]) {
            try {
                $this->service->queue($this->programId, $kind, $target);
                self::fail("queued {$kind}/{$target}");
            } catch (ValidationError) {
                $this->addToAssertionCount(1);
            }
        }
        self::assertSame([], $this->jobs->forProgram($this->programId));
    }

    public function testWhenRedisIsDownTheJobIsMarkedFailedWithAMessage(): void
    {
        $this->queue->down = true;
        $job = $this->service->queue($this->programId, 'explain', null);
        self::assertSame('failed', $job->status);
        self::assertSame(JobService::QUEUE_DOWN, $job->error);
        self::assertNotNull($job->finishedAt);
        self::assertNull($this->jobs->findActive($this->programId, 'explain', null));
        self::assertSame(["job {$job->id}: push failed: Connection refused [tcp://redis:6379]"], $this->logged);
    }

    public function testTask(): void
    {
        self::assertSame(['explain', null], JobService::task('explain'));
        self::assertSame(['translate', 'python'], JobService::task('python'));
        self::assertSame(['translate', 'php'], JobService::task('php'));
        $this->expectException(ValidationError::class);
        JobService::task('cobol');
    }
}
