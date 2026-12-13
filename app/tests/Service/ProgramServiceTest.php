<?php

declare(strict_types=1);

namespace App\Tests\Service;

use App\Model\Project;
use App\Repository\CopybookRepository;
use App\Repository\ProgramRepository;
use App\Repository\ProjectRepository;
use App\Service\ParseResult;
use App\Service\ProgramService;
use App\Service\ValidationError;
use App\Tests\DatabaseTestCase;
use App\Tests\FakeEngine;
use App\Tests\Uploads;

final class ProgramServiceTest extends DatabaseTestCase
{
    private FakeEngine $engine;
    private ProgramRepository $programs;
    private ProgramService $service;
    private Uploads $uploads;
    private Project $project;

    protected function setUp(): void
    {
        parent::setUp();
        $this->engine = new FakeEngine();
        $this->programs = new ProgramRepository($this->db);
        $this->service = new ProgramService($this->programs, new CopybookRepository($this->db), $this->engine);
        $this->uploads = new Uploads();
        $this->project = (new ProjectRepository($this->db))->create('Demo');
    }

    protected function tearDown(): void
    {
        $this->uploads->cleanup();
        parent::tearDown();
    }

    public function testUploadStoresTheProgramAndItsInputsWithoutExpectedOutput(): void
    {
        $id = $this->service->upload(
            $this->project->id,
            $this->uploads->file('hello.cbl', Uploads::HELLO),
            [
                $this->uploads->file('basic.txt', "WORLD\n"),
                $this->uploads->file('my case!.txt', "X\n"),
                $this->uploads->file('basic.in', "AGAIN\n"),
                $this->uploads->file('...', ''),
            ],
        );

        $program = $this->programs->find($id);
        self::assertNotNull($program);
        self::assertSame('HELLO', $program->name, 'the PROGRAM-ID by default');
        self::assertSame(Uploads::HELLO, $program->source);
        self::assertSame(11, $program->loc);
        self::assertSame(4, $program->testCases);
        self::assertSame([Uploads::HELLO], $this->engine->parsed);
        self::assertSame(['basic', 'basic-2', 'case-04', 'my-case'], $this->programs->caseNames($id));

        $rows = $this->rows('SELECT name, input, expected_output FROM test_case ORDER BY name');
        self::assertSame("WORLD\n", stream_get_contents($rows[0]['input']));
        self::assertNull($rows[0]['expected_output'], 'the reference comes from GnuCOBOL');
    }

    public function testAGivenNameWins(): void
    {
        $id = $this->service->upload(
            $this->project->id,
            $this->uploads->file('hello.COB', Uploads::HELLO),
            [$this->uploads->file('a.txt', "A\n")],
            '  Greeting   v2 ',
        );
        self::assertSame('Greeting v2', $this->programs->find($id)?->name);
    }

    public function testTheProgramFileIsChecked(): void
    {
        $this->assertRefused('Choose a COBOL source file.', null);
        $this->assertRefused('must end in .cbl, .cob, .cobol', $this->uploads->file('hello.txt', Uploads::HELLO));
        $this->assertRefused('larger than 256 KB', $this->uploads->file('big.cbl', str_repeat('*', 256 * 1024 + 1)));
        $this->assertRefused('larger than 256 KB', $this->uploads->file('big.cbl', '', UPLOAD_ERR_INI_SIZE));
        $this->assertRefused('did not upload completely', $this->uploads->file('cut.cbl', 'x', UPLOAD_ERR_PARTIAL));
        $this->assertRefused('is empty', $this->uploads->file('empty.cbl', " \n"));
        $this->assertRefused('must be text', $this->uploads->file('bin.cbl', "AB\0CD"));
        $this->assertRefused('must be text', $this->uploads->file('latin1.cbl', "CAF\xC9"));
        self::assertSame([], $this->engine->parsed, 'nothing reached the engine');
    }

    public function testTheTestInputsAreChecked(): void
    {
        $source = fn () => $this->uploads->file('hello.cbl', Uploads::HELLO);
        $this->assertRefused('at least one test input', $source(), []);
        $many = array_map(fn (int $i) => $this->uploads->file("{$i}.txt", 'x'), range(1, 17));
        $this->assertRefused('At most 16 test inputs', $source(), $many);
        $this->assertRefused('"big.txt" is larger than 64 KB', $source(), [$this->uploads->file('big.txt', str_repeat('x', 65537))]);
    }

    public function testTheEngineReadsTheProgramWithTheCopybooksOfItsProject(): void
    {
        $copybooks = new CopybookRepository($this->db);
        $copybooks->create($this->project->id, ['REC' => "       01  REC PIC X.\n"]);
        $other = (new ProjectRepository($this->db))->create('Other');
        $copybooks->create($other->id, ['ELSEWHERE' => "       01  E PIC X.\n"]);

        $this->service->upload(
            $this->project->id,
            $this->uploads->file('hello.cbl', Uploads::HELLO),
            [$this->uploads->file('a.txt', "A\n")],
        );
        self::assertSame([['REC' => "       01  REC PIC X.\n"]], $this->engine->copybooks, 'only its own project');
    }

    public function testAProgramThePipelineCannotHandleIsRefusedWithTheReason(): void
    {
        $this->engine->result = new ParseResult(false, 'unsupported construct: COMP-3 (line 6)');
        $this->assertRefused('cannot be translated yet: unsupported construct: COMP-3 (line 6)');
    }

    public function testAnUnreachableEngineIsExplained(): void
    {
        $this->engine->down = true;
        $this->assertRefused('Is engine-api running (make up)?');
    }

    public function testADuplicateNameInTheSameProjectIsRefused(): void
    {
        $this->service->upload($this->project->id, $this->uploads->file('h.cbl', Uploads::HELLO), [$this->uploads->file('a', 'x')]);
        $this->assertRefused('already has a program named "HELLO"');
        self::assertCount(1, $this->programs->forProject($this->project->id), 'the failed insert was rolled back');
    }

    public function testCaseNames(): void
    {
        self::assertSame('01-basic', ProgramService::caseName('01-basic.txt', 1));
        self::assertSame('a-b_c', ProgramService::caseName('../a b_c.txt', 1));
        self::assertSame('case-07', ProgramService::caseName('.txt', 7));
        self::assertSame(60, strlen(ProgramService::caseName(str_repeat('x', 80), 1)));
    }

    /** @param list<\App\Http\UploadedFile>|null $inputs */
    private function assertRefused(string $message, mixed $file = 'default', ?array $inputs = null): void
    {
        $file = $file === 'default' ? $this->uploads->file('hello.cbl', Uploads::HELLO) : $file;
        self::assertTrue($file === null || $file instanceof \App\Http\UploadedFile);
        try {
            $this->service->upload($this->project->id, $file, $inputs ?? [$this->uploads->file('in.txt', "X\n")]);
            self::fail("accepted; expected: {$message}");
        } catch (ValidationError $error) {
            self::assertStringContainsString($message, $error->getMessage());
        }
    }
}
