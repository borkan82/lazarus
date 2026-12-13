<?php

declare(strict_types=1);

namespace App\Tests\Service;

use App\Model\Project;
use App\Repository\CopybookRepository;
use App\Repository\ProgramRepository;
use App\Repository\ProjectRepository;
use App\Repository\ResultRepository;
use App\Service\EngineUnavailable;
use App\Service\ExportService;
use App\Tests\DatabaseTestCase;
use App\Tests\FakeEngine;
use App\Tests\Uploads;
use DateTimeImmutable;
use PDO;
use ZipArchive;

final class ExportServiceTest extends DatabaseTestCase
{
    private const NOW = '2026-12-13T10:00:00+00:00';

    private FakeEngine $engine;
    private ExportService $exports;
    private ProgramRepository $programs;
    private Project $project;

    protected function setUp(): void
    {
        parent::setUp();
        $this->engine = new FakeEngine(runtimes: ['python' => "# py runtime\n", 'php' => "<?php // runtime\n"]);
        $this->programs = new ProgramRepository($this->db);
        $this->exports = new ExportService(
            $this->programs,
            new CopybookRepository($this->db),
            new ResultRepository($this->db),
            $this->engine,
        );
        $this->project = (new ProjectRepository($this->db))->create('Demo / samples');
    }

    public function testOnlyTheNewestPassedTranslationWithTheCurrentRuntimeGoesIn(): void
    {
        (new CopybookRepository($this->db))->create($this->project->id, ['CUST-REC' => "       01  REC PIC X.\n"]);
        $hello = $this->program('HELLO', ['01-basic' => "WORLD\n", '02-empty' => '']);
        $this->translation($hello, 'python', 'passed', "print('old')\n", 'py', ['01-basic' => "HELLO WORLD\n", '02-empty' => "HELLO\n"]);
        $python = $this->translation($hello, 'python', 'passed', "print('hi')\n", 'py', ['01-basic' => "HELLO WORLD\n", '02-empty' => "HELLO\n"]);
        $this->translation($hello, 'python', 'failed', "print('newer, wrong')\n", 'py', ['01-basic' => "HELLO WORLD\n"]);
        $this->translation($hello, 'php', 'passed', "<?php echo 'hi';\n", 'an old runtime', ['01-basic' => "HELLO WORLD\n", '02-empty' => "HELLO\n"]);
        $failed = $this->program('FAILED', ['only' => "X\n"]);
        $this->translation($failed, 'python', 'failed', "print('x')\n", 'py', ['only' => "X\n"]);
        $this->program('NEW', ['case' => "Y\n"]);

        $files = $this->exports->files($this->project, new DateTimeImmutable(self::NOW));

        self::assertSame([
            'FAILED/cobol/program.cbl',
            'HELLO/cobol/program.cbl',
            'HELLO/python/cobol_runtime.py',
            'HELLO/python/program.py',
            'HELLO/tests/01-basic/expected_output.txt',
            'HELLO/tests/01-basic/input.txt',
            'HELLO/tests/02-empty/expected_output.txt',
            'HELLO/tests/02-empty/input.txt',
            'NEW/cobol/program.cbl',
            'README.md',
            'copybooks/CUST-REC.cpy',
            'manifest.json',
            'run_tests.sh',
        ], array_keys($files));
        self::assertSame("print('hi')\n", $files['HELLO/python/program.py'], 'the newest passed one, not the newer failed one');
        self::assertSame("# py runtime\n", $files['HELLO/python/cobol_runtime.py']);
        self::assertSame("HELLO WORLD\n", $files['HELLO/tests/01-basic/expected_output.txt']);
        self::assertSame("WORLD\n", $files['HELLO/tests/01-basic/input.txt']);
        self::assertSame(Uploads::HELLO, $files['HELLO/cobol/program.cbl']);

        $manifest = json_decode($files['manifest.json'], true, 32, JSON_THROW_ON_ERROR);
        self::assertIsArray($manifest);
        self::assertSame('Demo / samples', $manifest['project']);
        self::assertSame(self::NOW, $manifest['exported_at']);
        self::assertSame(['python' => ['file' => 'cobol_runtime.py', 'sha256' => hash('sha256', "# py runtime\n")],
            'php' => ['file' => 'cobol_runtime.php', 'sha256' => hash('sha256', "<?php // runtime\n")]], $manifest['runtimes']);
        [$failedEntry, $helloEntry, $newEntry] = $manifest['programs'];
        self::assertSame('exported', $helloEntry['translations']['python']['status']);
        self::assertSame($python, $helloEntry['translations']['python']['translation_id']);
        self::assertSame('python/program.py', $helloEntry['translations']['python']['file']);
        self::assertSame('translate_python@v1', $helloEntry['translations']['python']['prompt']);
        self::assertSame(2, $helloEntry['translations']['python']['cases_passed']);
        self::assertSame('left_out', $helloEntry['translations']['php']['status']);
        self::assertStringContainsString('another cobol_runtime.php than the engine has now', $helloEntry['translations']['php']['reason']);
        self::assertSame([['case' => '01-basic', 'folder' => 'tests/01-basic'], ['case' => '02-empty', 'folder' => 'tests/02-empty']], $helloEntry['tests']);
        self::assertSame('no translation to Python has passed its tests yet', $failedEntry['translations']['python']['reason']);
        self::assertSame([], $failedEntry['tests'], 'no proven reference output to ship');
        self::assertSame('not translated to PHP yet', $newEntry['translations']['php']['reason']);
        self::assertSame([['name' => 'CUST-REC', 'file' => 'copybooks/CUST-REC.cpy', 'sha256' => hash('sha256', "       01  REC PIC X.\n")]], $manifest['copybooks']);

        $script = $files['run_tests.sh'];
        self::assertStringContainsString('check python "python3 -E -s" HELLO/python/program.py HELLO/tests' . "\n", $script);
        self::assertStringNotContainsString('check php', $script);
        self::assertStringContainsString('cd "$(dirname "$0")" || exit 2', $script);
        self::assertStringContainsString("sed 's/\\r\$//'", $script);

        $readme = $files['README.md'];
        self::assertStringStartsWith("# Demo / samples: translated from COBOL\n", $readme);
        self::assertStringContainsString('with 1 translation(s)', $readme);
        self::assertStringContainsString('| HELLO | `HELLO/` | passed 2 of 2 cases | left out: it passed with another', $readme);
        self::assertStringContainsString('cobc -x -I ../copybooks -o program cobol/program.cbl', $readme);
    }

    public function testPathsAreSafeAndUnique(): void
    {
        $this->program('../../etc/passwd', ['a' => '']);
        $this->program('etc passwd', ['a' => '']);
        $this->program('copybooks', ['a' => '']);
        $this->program('***', ['a' => '']);

        $files = $this->exports->files($this->project, new DateTimeImmutable(self::NOW));
        $folders = array_values(array_unique(array_map(static fn (string $p): string => explode('/', $p)[0], array_keys($files))));
        sort($folders);
        $ids = $this->rows('SELECT name, id FROM program', PDO::FETCH_KEY_PAIR);

        self::assertSame(
            ['README.md', 'copybooks-' . $ids['copybooks'], 'etc-passwd', 'etc-passwd-' . $ids['etc passwd'], 'manifest.json', 'program-' . $ids['***'], 'run_tests.sh'],
            $folders,
        );
        self::assertSame('Demo-samples', ExportService::slug($this->project->name, 'x'));
        self::assertSame('x', ExportService::slug('..', 'x'));
    }

    public function testATranslationWhoseRunsMissACaseIsLeftOut(): void
    {
        $id = $this->program('HELLO', ['a' => "1\n", 'b' => "2\n"]);
        $this->translation($id, 'python', 'passed', "print()\n", 'py', ['a' => "1\n"]);

        $manifest = json_decode($this->exports->files($this->project, new DateTimeImmutable(self::NOW))['manifest.json'], true);
        self::assertIsArray($manifest);
        self::assertSame('its test runs do not cover every test case of the program', $manifest['programs'][0]['translations']['python']['reason']);
    }

    public function testTheZipHasOneTopFolderAndAnExecutableScript(): void
    {
        $id = $this->program('HELLO', ['a' => "1\n"]);
        $this->translation($id, 'php', 'passed', "<?php echo 1;\n", 'php', ['a' => "1\n"]);

        $export = $this->exports->export($this->project);
        self::assertSame('Demo-samples.zip', $export->fileName);
        $path = (string) tempnam(sys_get_temp_dir(), 'test');
        file_put_contents($path, $export->bytes);
        $zip = new ZipArchive();
        self::assertTrue($zip->open($path));
        $names = [];
        for ($i = 0; $i < $zip->numFiles; $i++) {
            $names[] = (string) $zip->getNameIndex($i);
        }
        self::assertContains('Demo-samples/HELLO/php/program.php', $names);
        self::assertContains('Demo-samples/HELLO/php/cobol_runtime.php', $names);
        self::assertSame([], array_filter($names, static fn (string $n): bool => !str_starts_with($n, 'Demo-samples/')));
        self::assertSame("<?php echo 1;\n", $zip->getFromName('Demo-samples/HELLO/php/program.php'));
        $zip->getExternalAttributesName('Demo-samples/run_tests.sh', $opsys, $attributes);
        self::assertSame(0o100755, $attributes >> 16);
        $zip->close();
        unlink($path);
    }

    public function testTheEngineIsNeededOnlyForAPassedTranslation(): void
    {
        $id = $this->program('HELLO', ['a' => "1\n"]);
        $this->engine->down = true;
        self::assertArrayHasKey('README.md', $this->exports->files($this->project, new DateTimeImmutable(self::NOW)));

        $this->translation($id, 'python', 'passed', "print(1)\n", 'py', ['a' => "1\n"]);
        $this->expectException(EngineUnavailable::class);
        $this->exports->files($this->project, new DateTimeImmutable(self::NOW));
    }

    /** @param array<string, string> $inputs case name => input */
    private function program(string $name, array $inputs): int
    {
        $cases = [];
        foreach ($inputs as $case => $input) {
            $cases[] = ['name' => $case, 'input' => $input, 'expected' => null];
        }

        return $this->programs->create($this->project->id, $name, Uploads::HELLO, $cases);
    }

    /**
     * A translation as the worker stores it, with one passed test run per reference.
     *
     * @param string $runtime 'py' / 'php' for the fake engine's runtime, anything else for another one
     * @param array<string, string> $references case name => reference output
     */
    private function translation(int $programId, string $target, string $status, string $code, string $runtime, array $references): int
    {
        $runtimeSource = ['py' => "# py runtime\n", 'php' => "<?php // runtime\n"][$runtime] ?? $runtime;
        $statement = $this->pdo->prepare(
            'INSERT INTO translation (program_id, target, mode, model, prompt_name, prompt_version, status,'
            . " attempts, stop_reason, code, record) VALUES (:program, :target, 'expressions', 'qwen',"
            . " :prompt, 1, :status, 1, 'passed', :code, :record) RETURNING id"
        );
        $statement->execute([
            'program' => $programId,
            'target' => $target,
            'prompt' => 'translate_' . $target,
            'status' => $status,
            'code' => $code,
            'record' => json_encode(['runtime_sha256' => hash('sha256', $runtimeSource)]),
        ]);
        $id = (int) $statement->fetchColumn();
        $cases = $this->rows("SELECT name, id FROM test_case WHERE program_id = {$programId}", PDO::FETCH_KEY_PAIR);
        $run = $this->pdo->prepare(
            'INSERT INTO test_run (translation_id, test_case_id, passed, reference, actual_output, duration_ms)'
            . ' VALUES (:translation, :case, :passed, :reference, :actual, 5)'
        );
        foreach ($references as $case => $reference) {
            $run->bindValue('translation', $id, PDO::PARAM_INT);
            $run->bindValue('case', $cases[$case], PDO::PARAM_INT);
            $run->bindValue('passed', $status === 'passed', PDO::PARAM_BOOL);
            $run->bindValue('reference', $reference, PDO::PARAM_LOB);
            $run->bindValue('actual', $reference, PDO::PARAM_LOB);
            $run->execute();
        }

        return $id;
    }
}
