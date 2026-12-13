<?php

declare(strict_types=1);

namespace App\Tests\Service;

use App\Model\Project;
use App\Repository\CopybookRepository;
use App\Repository\ProjectRepository;
use App\Service\CopybookService;
use App\Service\ValidationError;
use App\Tests\DatabaseTestCase;
use App\Tests\Uploads;

final class CopybookServiceTest extends DatabaseTestCase
{
    private const REC = "       01  REC.\n           05  REC-A PIC X(3).\n";

    private CopybookRepository $copybooks;
    private CopybookService $service;
    private Uploads $uploads;
    private Project $project;

    protected function setUp(): void
    {
        parent::setUp();
        $this->copybooks = new CopybookRepository($this->db);
        $this->service = new CopybookService($this->copybooks);
        $this->uploads = new Uploads();
        $this->project = (new ProjectRepository($this->db))->create('Demo');
    }

    protected function tearDown(): void
    {
        $this->uploads->cleanup();
        parent::tearDown();
    }

    public function testStoresEveryFileUnderItsFileName(): void
    {
        $stored = $this->service->upload($this->project->id, [
            $this->uploads->file('CUST-REC.cpy', self::REC),
            $this->uploads->file('totals.CBL', "       01  T PIC 9(5).\n"),
        ]);

        self::assertSame(['CUST-REC', 'totals'], $stored);
        self::assertSame(
            ['CUST-REC' => self::REC, 'totals' => "       01  T PIC 9(5).\n"],
            $this->copybooks->sources($this->project->id),
        );
        $listed = $this->copybooks->forProject($this->project->id);
        self::assertSame(['CUST-REC', 'totals'], array_map(static fn ($c): string => $c->name, $listed));
        self::assertSame(2, $listed[0]->loc);
        self::assertSame(hash('sha256', self::REC), $listed[0]->sourceSha256);
    }

    public function testANameTheProjectHasIsRefusedInAnyCase(): void
    {
        $this->service->upload($this->project->id, [$this->uploads->file('REC.cpy', self::REC)]);

        $this->assertRefused([$this->uploads->file('rec.cob', self::REC)], 'already has a copybook named rec');
        $this->assertRefused(
            [$this->uploads->file('NEW.cpy', self::REC), $this->uploads->file('new.cbl', self::REC)],
            'already has a copybook named new',
        );
        self::assertSame(['REC'], array_keys($this->copybooks->sources($this->project->id)), 'nothing more stored');
    }

    public function testTheFilesAreChecked(): void
    {
        $this->assertRefused([], 'Choose one or more copybook files.');
        $this->assertRefused([$this->uploads->file('rec.txt', self::REC)], 'must end in .cpy');
        $this->assertRefused([$this->uploads->file('-rec.cpy', self::REC)], 'a copybook name is what COPY names');
        $this->assertRefused([$this->uploads->file('my rec.cpy', self::REC)], 'a copybook name is what COPY names');
        $this->assertRefused([$this->uploads->file(str_repeat('A', 32) . '.cpy', self::REC)], 'at most 31');
        $this->assertRefused([$this->uploads->file('rec.cpy', "  \n")], 'The copybook rec is empty.');
        $this->assertRefused([$this->uploads->file('rec.cpy', "\xff\xfe")], 'must be text');
        $big = str_repeat('*', CopybookService::MAX_BYTES + 1);
        $this->assertRefused([$this->uploads->file('rec.cpy', $big)], 'larger than 256 KB');
        $this->assertRefused([$this->uploads->file('rec.cpy', self::REC, UPLOAD_ERR_PARTIAL)], 'did not upload completely');
        self::assertSame([], $this->copybooks->sources($this->project->id));
    }

    public function testAProjectHoldsAtMostSoMany(): void
    {
        $files = [];
        for ($i = 0; $i <= CopybookService::MAX_PER_PROJECT; ++$i) {
            $files[] = $this->uploads->file("C{$i}.cpy", self::REC);
        }
        $this->assertRefused($files, 'at most ' . CopybookService::MAX_PER_PROJECT . ' copybooks');
    }

    /** @param list<\App\Http\UploadedFile> $files */
    private function assertRefused(array $files, string $message): void
    {
        try {
            $this->service->upload($this->project->id, $files);
            self::fail("not refused: {$message}");
        } catch (ValidationError $error) {
            self::assertStringContainsString($message, $error->getMessage());
        }
    }
}
