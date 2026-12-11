<?php

declare(strict_types=1);

namespace App\Service;

use App\Repository\DuplicateName;
use App\Repository\ProgramRepository;
use App\Repository\ProjectRepository;

/**
 * Loads the repo's samples (samples/NN-name/) into one demo project, with
 * their hand-checked expected output, so the worker checks the original
 * COBOL against it as well as the translation.
 *
 * Every sample is read and checked by engine-api before anything is stored,
 * so a bad sample stores nothing. Running it again is safe: a program that
 * is already in the demo project is left alone, also when its source has
 * changed since (reported as such, never overwritten).
 */
final readonly class SampleImporter
{
    public const PROJECT = 'Demo samples';

    public function __construct(
        private ProjectRepository $projects,
        private ProgramRepository $programs,
        private EngineClient $engine,
    ) {
    }

    /**
     * @return list<SampleImport> one entry per sample, in name order
     * @throws ValidationError when the directory or a sample is not usable
     */
    public function import(string $samplesDir): array
    {
        $samples = [];
        foreach (self::sampleDirs($samplesDir) as $name => $dir) {
            $samples[$name] = $this->read($name, $dir);
        }
        $projectId = $this->projectId();

        $report = [];
        foreach ($samples as $name => [$source, $cases]) {
            $stored = $this->programs->sourceSha256($projectId, $name);
            if ($stored !== null) {
                $status = hash_equals($stored, hash('sha256', $source)) ? SampleImport::UNCHANGED : SampleImport::CHANGED;
                $report[] = new SampleImport($name, $status, count($cases));
                continue;
            }
            try {
                $id = $this->programs->create($projectId, $name, $source, $cases);
            } catch (DuplicateName) {
                // Imported by a concurrent run in the meantime.
                $report[] = new SampleImport($name, SampleImport::UNCHANGED, count($cases));
                continue;
            }
            $report[] = new SampleImport($name, SampleImport::IMPORTED, count($cases), $id);
        }

        return $report;
    }

    public function project(): ?int
    {
        return $this->projects->findByName(self::PROJECT)?->id;
    }

    private function projectId(): int
    {
        $project = $this->projects->findByName(self::PROJECT);
        if ($project !== null) {
            return $project->id;
        }
        try {
            return $this->projects->create(self::PROJECT)->id;
        } catch (DuplicateName) {
            $project = $this->projects->findByName(self::PROJECT);
            assert($project !== null);

            return $project->id;
        }
    }

    /**
     * The sample directories (named like 01-payroll, as in the Makefile), by name.
     *
     * @return array<string, string>
     * @throws ValidationError
     */
    private static function sampleDirs(string $samplesDir): array
    {
        if (!is_dir($samplesDir)) {
            throw new ValidationError("The samples directory {$samplesDir} does not exist.");
        }
        $dirs = [];
        foreach (scandir($samplesDir) ?: [] as $entry) {
            $path = $samplesDir . '/' . $entry;
            if (preg_match('/^[0-9][A-Za-z0-9_-]*$/', $entry) === 1 && is_dir($path)) {
                $dirs[$entry] = $path;
            }
        }
        if ($dirs === []) {
            throw new ValidationError("No samples (directories like 01-payroll) in {$samplesDir}.");
        }
        ksort($dirs, SORT_STRING);

        return $dirs;
    }

    /**
     * The source and the test cases of one sample, checked like an upload.
     *
     * @return array{string, list<array{name: string, input: string, expected: string}>}
     * @throws ValidationError
     */
    private function read(string $name, string $dir): array
    {
        if (strlen($name) > ProgramService::MAX_NAME_LENGTH) {
            throw new ValidationError("Sample {$name}: the name is longer than " . ProgramService::MAX_NAME_LENGTH . ' characters.');
        }
        $source = self::file("{$dir}/program.cbl", "Sample {$name}: program.cbl");
        if (strlen($source) > ProgramService::MAX_SOURCE_BYTES || trim($source) === ''
            || !mb_check_encoding($source, 'UTF-8') || str_contains($source, "\0")) {
            throw new ValidationError("Sample {$name}: program.cbl must be UTF-8 text of at most "
                . intdiv(ProgramService::MAX_SOURCE_BYTES, 1024) . ' KB.');
        }
        try {
            $parsed = $this->engine->parse($source);
        } catch (EngineUnavailable $error) {
            throw new ValidationError(
                'Could not check the samples: ' . $error->getMessage() . ' Is engine-api running (make up)?'
            );
        }
        if (!$parsed->supported) {
            throw new ValidationError("Sample {$name} cannot be translated: " . ($parsed->error ?? 'unknown reason'));
        }

        $cases = [];
        foreach (scandir("{$dir}/cases") ?: [] as $case) {
            $caseDir = "{$dir}/cases/{$case}";
            if ($case === '.' || $case === '..' || !is_dir($caseDir)) {
                continue;
            }
            if (preg_match('/^[A-Za-z0-9_-]{1,100}$/', $case) !== 1) {
                throw new ValidationError("Sample {$name}: the case name \"{$case}\" may only use letters, digits, - and _.");
            }
            $cases[] = [
                'name' => $case,
                'input' => self::file("{$caseDir}/input.txt", "Sample {$name}, case {$case}: input.txt"),
                // Hand-checked: the original COBOL must still print exactly this.
                'expected' => self::file("{$caseDir}/expected_output.txt", "Sample {$name}, case {$case}: expected_output.txt"),
            ];
        }
        if ($cases === []) {
            throw new ValidationError("Sample {$name} has no test cases (cases/<name>/input.txt and expected_output.txt).");
        }
        usort($cases, static fn (array $a, array $b): int => strcmp($a['name'], $b['name']));

        return [$source, $cases];
    }

    /** @throws ValidationError */
    private static function file(string $path, string $what): string
    {
        $data = is_file($path) ? file_get_contents($path) : false;
        if ($data === false) {
            throw new ValidationError("{$what} is missing or cannot be read.");
        }

        return $data;
    }
}
