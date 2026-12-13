<?php

declare(strict_types=1);

namespace App\Tests\Repository;

use App\Repository\ProgramRepository;
use App\Repository\ProjectRepository;
use App\Repository\ResultRepository;
use App\Tests\DatabaseTestCase;
use App\Tests\Uploads;
use PDO;

/** Reads the rows the worker writes (engine/src/engine/jobs/store.py). */
final class ResultRepositoryTest extends DatabaseTestCase
{
    private ResultRepository $results;
    private int $projectId;
    private int $programId;

    protected function setUp(): void
    {
        parent::setUp();
        $this->results = new ResultRepository($this->db);
        $project = (new ProjectRepository($this->db))->create('Demo');
        $this->projectId = $project->id;
        $this->programId = (new ProgramRepository($this->db))->create($project->id, 'HELLO', Uploads::HELLO, [
            ['name' => 'b-case', 'input' => "B\n", 'expected' => null],
            ['name' => 'a-case', 'input' => "A\n", 'expected' => null],
        ]);
    }

    public function testNothingYet(): void
    {
        self::assertNull($this->results->latestExplanation($this->programId));
        self::assertNull($this->results->latestTranslation($this->programId, 'python'));
        self::assertNull($this->results->translation(1));
    }

    public function testLatestExplanation(): void
    {
        $insert = $this->pdo->prepare(
            'INSERT INTO explanation (program_id, model, prompt_version, status, summary, paragraphs, problems, record)'
            . " VALUES (:program, 'm', 3, :status, :summary, :paragraphs, :problems, '{}')"
        );
        $insert->execute([
            'program' => $this->programId, 'status' => 'failed_checks', 'summary' => 'old',
            'paragraphs' => '{}', 'problems' => '["missing MAIN-PARA"]',
        ]);
        $insert->execute([
            'program' => $this->programId, 'status' => 'passed_checks', 'summary' => 'Greets.',
            'paragraphs' => '{"MAIN-PARA": "Reads a name."}', 'problems' => '[]',
        ]);

        $explanation = $this->results->latestExplanation($this->programId);
        self::assertNotNull($explanation);
        self::assertTrue($explanation->passedChecks());
        self::assertSame('Greets.', $explanation->summary);
        self::assertSame(3, $explanation->promptVersion);
        self::assertSame(['MAIN-PARA' => 'Reads a name.'], $explanation->paragraphs);
        self::assertSame([], $explanation->problems);
    }

    public function testLatestTranslationPerTargetWithItsRuns(): void
    {
        $older = $this->translation('python', 'failed', null);
        $python = $this->translation('python', 'passed', "print('x')\n");
        $php = $this->translation('php', 'failed', '<?php');
        $cases = $this->rows('SELECT name, id FROM test_case', PDO::FETCH_KEY_PAIR);
        $run = $this->pdo->prepare(
            'INSERT INTO test_run (translation_id, test_case_id, passed, reference, actual_output, stderr, diff, duration_ms)'
            . ' VALUES (:translation, :case, :passed, :reference, :actual, :stderr, :diff, 12)'
        );
        foreach ([[$python, 'b-case', true, "HELLO B\n", "HELLO B\n"], [$python, 'a-case', false, "HELLO A\n", "HELLO \xFF\n"]] as $r) {
            $run->bindValue('translation', $r[0]);
            $run->bindValue('case', $cases[$r[1]]);
            $run->bindValue('passed', $r[2], PDO::PARAM_BOOL);
            $run->bindValue('reference', $r[3], PDO::PARAM_LOB);
            $run->bindValue('actual', $r[4], PDO::PARAM_LOB);
            $run->bindValue('stderr', $r[2] ? '' : 'oops');
            $run->bindValue('diff', $r[2] ? '' : "-HELLO A\n+HELLO ?");
            $run->execute();
        }

        $latest = $this->results->latestTranslation($this->programId, 'python');
        self::assertNotNull($latest);
        self::assertSame($python, $latest->id);
        self::assertTrue($latest->passed());
        self::assertSame(['a-case', 'b-case'], array_map(static fn ($run): string => $run->caseName, $latest->runs));
        self::assertSame(1, $latest->passedRuns());
        self::assertSame("HELLO \xFF\n", $latest->runs[0]->actualOutput, 'bytes as stored');
        self::assertSame("HELLO ?\n", $latest->toArray()['test_runs'][0]['actual_output'], 'JSON gets valid UTF-8');
        self::assertSame('oops', $latest->runs[0]->stderr);

        self::assertSame($php, $this->results->latestTranslation($this->programId, 'php')?->id);
        $first = $this->results->translation($older);
        self::assertNotNull($first);
        self::assertNull($first->code);
        self::assertSame([], $first->runs);
    }

    public function testLatestStatusPerProgramAndTarget(): void
    {
        $projectId = $this->projectId;
        self::assertSame([], $this->results->latestStatuses($projectId), 'nothing translated yet');

        $this->translation('python', 'passed', null);
        $this->translation('python', 'failed', null);
        $this->translation('php', 'failed', null);
        $this->translation('php', 'passed', null);

        self::assertSame(
            [$this->programId => ['php' => 'passed', 'python' => 'failed']],
            $this->results->latestStatuses($projectId),
        );
        self::assertSame([], $this->results->latestStatuses($projectId + 1), 'another project');
    }

    private function translation(string $target, string $status, ?string $code): int
    {
        $statement = $this->pdo->prepare(
            'INSERT INTO translation (program_id, target, mode, model, prompt_name, prompt_version, status,'
            . " attempts, stop_reason, code, record) VALUES (:program, :target, 'paragraphs', 'm',"
            . " 'translate_python', 4, :status, 2, 'passed', :code, '{}') RETURNING id"
        );
        $statement->execute(['program' => $this->programId, 'target' => $target, 'status' => $status, 'code' => $code]);

        return (int) $statement->fetchColumn();
    }
}
