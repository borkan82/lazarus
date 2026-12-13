<?php

declare(strict_types=1);

namespace App\Tests\Service;

use App\Database;
use App\Repository\CopybookRepository;
use App\Repository\ProgramRepository;
use App\Repository\ProjectRepository;
use App\Service\ParseResult;
use App\Service\SampleImport;
use App\Service\SampleImporter;
use App\Service\ValidationError;
use App\Tests\DatabaseTestCase;
use App\Tests\FakeEngine;
use App\Tests\Uploads;

final class SampleImporterTest extends DatabaseTestCase
{
    private string $dir;
    private FakeEngine $engine;
    private SampleImporter $importer;

    protected function setUp(): void
    {
        parent::setUp();
        $this->dir = sys_get_temp_dir() . '/samples-' . bin2hex(random_bytes(6));
        mkdir($this->dir);
        $this->engine = new FakeEngine();
        $this->importer = new SampleImporter(
            new ProjectRepository($this->db),
            new ProgramRepository($this->db),
            new CopybookRepository($this->db),
            $this->engine,
        );
    }

    protected function tearDown(): void
    {
        exec('rm -rf ' . escapeshellarg($this->dir));
        parent::tearDown();
    }

    public function testImportsEverySampleWithItsHandCheckedOutput(): void
    {
        $this->sample('02-world', ['02-empty' => ["END\n", "NOTHING\n"], '01-basic' => ["A\nEND\n", "HELLO A\r\n"]]);
        $this->sample('01-hello', ['01-basic' => ["X\n", "HELLO X\n"]]);
        mkdir($this->dir . '/docs');
        file_put_contents($this->dir . '/README.md', 'not a sample');

        $report = $this->importer->import($this->dir);

        self::assertSame(['01-hello', '02-world'], array_map(static fn (SampleImport $s): string => $s->name, $report));
        self::assertSame([SampleImport::IMPORTED, SampleImport::IMPORTED], array_map(static fn (SampleImport $s): string => $s->status, $report));
        self::assertSame([1, 2], array_map(static fn (SampleImport $s): int => $s->cases, $report));
        self::assertSame([Uploads::HELLO, Uploads::HELLO], $this->engine->parsed, 'every source checked by engine-api');

        $project = (new ProjectRepository($this->db))->findByName(SampleImporter::PROJECT);
        self::assertNotNull($project);
        self::assertSame($project->id, $this->importer->project());
        $programs = (new ProgramRepository($this->db))->forProject($project->id);
        self::assertSame(['01-hello', '02-world'], array_map(static fn ($p): string => $p->name, $programs));
        self::assertSame(Uploads::HELLO, $programs[0]->source);

        $cases = $this->rows(
            'SELECT p.name AS program, c.name, c.input, c.expected_output FROM test_case c'
            . ' JOIN program p ON p.id = c.program_id ORDER BY p.name, c.name'
        );
        $cases = array_map(static fn (array $row): array => [
            $row['program'],
            $row['name'],
            Database::bytes($row['input']),
            Database::bytes($row['expected_output']),
        ], $cases);
        self::assertSame([
            ['01-hello', '01-basic', "X\n", "HELLO X\n"],
            ['02-world', '01-basic', "A\nEND\n", "HELLO A\r\n"],
            ['02-world', '02-empty', "END\n", "NOTHING\n"],
        ], $cases, 'bytes kept exactly, expected output never NULL');
    }

    public function testRunningAgainLeavesImportedProgramsAlone(): void
    {
        $this->sample('01-hello', ['01-basic' => ["X\n", "HELLO X\n"]]);
        $this->sample('02-world', ['01-basic' => ["X\n", "HELLO X\n"]]);
        $this->importer->import($this->dir);

        file_put_contents($this->dir . '/02-world/program.cbl', Uploads::HELLO . "      * changed\n");
        $this->sample('03-new', ['01-basic' => ["X\n", "HELLO X\n"]]);
        $report = $this->importer->import($this->dir);

        self::assertSame(
            [SampleImport::UNCHANGED, SampleImport::CHANGED, SampleImport::IMPORTED],
            array_map(static fn (SampleImport $s): string => $s->status, $report),
        );
        self::assertSame(1, $this->scalar('SELECT count(*) FROM project'));
        self::assertSame(3, $this->scalar('SELECT count(*) FROM program'));
        self::assertSame(
            hash('sha256', Uploads::HELLO),
            $this->scalar("SELECT source_sha256 FROM program WHERE name = '02-world'"),
            'a changed sample is never overwritten',
        );
    }

    public function testTheCopybooksOfTheSamplesGoToTheDemoProject(): void
    {
        $rec = "       01  REC PIC X.\n";
        $this->sample('01-hello', ['01-basic' => ["X\n", "HELLO X\n"]], ['REC.cpy' => $rec]);
        $this->sample('02-world', ['01-basic' => ["X\n", "HELLO X\n"]], ['rec.cpy' => $rec, 'TOTALS.cpy' => "T\n"]);
        $this->sample('03-plain', ['01-basic' => ["X\n", "HELLO X\n"]]);

        $this->importer->import($this->dir);

        self::assertSame(
            [['REC' => $rec], ['TOTALS' => "T\n", 'rec' => $rec], []],
            $this->engine->copybooks,
            'each sample is checked with its own copybooks',
        );
        $project = $this->importer->project();
        self::assertNotNull($project);
        $stored = new CopybookRepository($this->db);
        self::assertSame(['REC' => $rec, 'TOTALS' => "T\n"], $stored->sources($project), 'one copybook per name');

        $this->importer->import($this->dir);
        self::assertSame(2, $this->scalar('SELECT count(*) FROM copybook'), 'running again adds nothing');
    }

    public function testSamplesMayNotDisagreeAboutACopybook(): void
    {
        $this->sample('01-hello', ['01-basic' => ["X\n", "HELLO X\n"]], ['REC.cpy' => "A\n"]);
        $this->sample('02-world', ['01-basic' => ["X\n", "HELLO X\n"]], ['REC.cpy' => "B\n"]);
        $this->assertRefused('Samples 01-hello and 02-world both have a copybook REC, with different text.');
        self::assertSame(0, $this->scalar('SELECT count(*) FROM copybook'));

        $this->sample('02-world', ['01-basic' => ["X\n", "HELLO X\n"]], ['REC.cpy' => "A\n", 'bad name.cpy' => "C\n"]);
        $this->assertRefused('Sample 02-world, copybooks/bad name.cpy:');
    }

    public function testAnUnsupportedSampleStoresNothing(): void
    {
        $this->sample('01-hello', ['01-basic' => ["X\n", "HELLO X\n"]]);
        $this->sample('02-packed', ['01-basic' => ["X\n", "HELLO X\n"]]);
        $this->engine->result = new ParseResult(false, 'COMP-3 is not supported yet');

        $this->assertRefused('Sample 01-hello cannot be translated: COMP-3 is not supported yet');
    }

    public function testASampleNeedsCasesWithExpectedOutput(): void
    {
        $this->sample('01-hello', []);
        $this->assertRefused('Sample 01-hello has no test cases');

        $this->sample('01-hello', ['01-basic' => ["X\n", "HELLO X\n"]]);
        unlink($this->dir . '/01-hello/cases/01-basic/expected_output.txt');
        $this->assertRefused('Sample 01-hello, case 01-basic: expected_output.txt is missing');
    }

    public function testTheEngineMustBeReachable(): void
    {
        $this->sample('01-hello', ['01-basic' => ["X\n", "HELLO X\n"]]);
        $this->engine->down = true;
        $this->assertRefused('Is engine-api running (make up)?');
    }

    public function testTheDirectoryMustHoldSamples(): void
    {
        $this->assertRefused('No samples (directories like 01-payroll)');
        $this->expectException(ValidationError::class);
        $this->expectExceptionMessage('does not exist');
        $this->importer->import($this->dir . '/missing');
    }

    private function assertRefused(string $message): void
    {
        try {
            $this->importer->import($this->dir);
            self::fail('expected a ValidationError');
        } catch (ValidationError $error) {
            self::assertStringContainsString($message, $error->getMessage());
        }
        self::assertSame(0, $this->scalar('SELECT count(*) FROM project'));
        self::assertSame(0, $this->scalar('SELECT count(*) FROM program'));
    }

    /**
     * @param array<string, array{string, string}> $cases name => [input, expected output]
     * @param array<string, string> $copybooks file name in copybooks/ => text
     */
    private function sample(string $name, array $cases, array $copybooks = []): void
    {
        $dir = "{$this->dir}/{$name}";
        @mkdir("{$dir}/cases", 0o777, true);
        file_put_contents("{$dir}/program.cbl", Uploads::HELLO);
        foreach ($cases as $case => [$input, $expected]) {
            @mkdir("{$dir}/cases/{$case}");
            file_put_contents("{$dir}/cases/{$case}/input.txt", $input);
            file_put_contents("{$dir}/cases/{$case}/expected_output.txt", $expected);
        }
        if ($copybooks !== []) {
            @mkdir("{$dir}/copybooks");
            foreach ($copybooks as $file => $text) {
                file_put_contents("{$dir}/copybooks/{$file}", $text);
            }
        }
    }
}
