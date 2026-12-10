<?php

declare(strict_types=1);

namespace App\Tests\Service;

use App\Repository\ProjectRepository;
use App\Service\ProjectService;
use App\Service\ValidationError;
use App\Tests\DatabaseTestCase;

final class ProjectServiceTest extends DatabaseTestCase
{
    private ProjectService $service;

    protected function setUp(): void
    {
        parent::setUp();
        $this->service = new ProjectService(new ProjectRepository($this->db));
    }

    public function testCreateTidiesTheNameAndListsByName(): void
    {
        $this->service->create('  zeta   payroll ');
        $this->service->create('Alpha');
        self::assertSame(['Alpha', 'zeta payroll'], array_map(
            static fn ($p): string => $p->name,
            $this->service->all(),
        ));
    }

    public function testDuplicateNameIsAValidationError(): void
    {
        $this->service->create('Demo');
        $this->expectException(ValidationError::class);
        $this->expectExceptionMessage('A project named "Demo" already exists.');
        $this->service->create(' Demo ');
    }

    public function testEmptyAndTooLongNamesAreRefused(): void
    {
        foreach (['', '   ', str_repeat('x', 101)] as $name) {
            try {
                $this->service->create($name);
                self::fail("accepted {$name}");
            } catch (ValidationError) {
                $this->addToAssertionCount(1);
            }
        }
        self::assertSame([], $this->service->all());
    }

    public function testFind(): void
    {
        $project = $this->service->create('Demo');
        $repository = new ProjectRepository($this->db);
        self::assertSame('Demo', $repository->find($project->id)?->name);
        self::assertNull($repository->find($project->id + 1));
    }
}
