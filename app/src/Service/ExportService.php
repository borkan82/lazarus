<?php

declare(strict_types=1);

namespace App\Service;

use App\Model\Program;
use App\Model\Project;
use App\Model\TestRun;
use App\Model\Translation;
use App\Repository\CopybookRepository;
use App\Repository\ProgramRepository;
use App\Repository\ResultRepository;
use DateTimeImmutable;
use RuntimeException;
use ZipArchive;

/**
 * A project's translations as a zip: for each program and target, the newest
 * translation that passed its equivalence tests, runnable next to its
 * runtime, with the original COBOL, the copybooks, the test cases it passed
 * (input and reference output), run_tests.sh, README.md and manifest.json.
 *
 * Only proven code goes in. A passed translation is left out, with the
 * reason in README.md and manifest.json, when it was tested with another
 * runtime than the engine has now (the app no longer has the old one) or when
 * its test runs do not cover every test case of the program.
 *
 * Every path in the zip is made from safe characters here, never taken from a
 * name as given.
 */
final readonly class ExportService
{
    /** target => [label, file extension, interpreter command of run_tests.sh] */
    public const TARGETS = [
        'python' => ['Python', 'py', 'python3 -E -s'],
        'php' => ['PHP', 'php', 'php'],
    ];
    public const FORMAT = 1;

    public function __construct(
        private ProgramRepository $programs,
        private CopybookRepository $copybooks,
        private ResultRepository $results,
        private EngineClient $engine,
    ) {
    }

    /**
     * @throws EngineUnavailable when a passed translation needs the runtime and the engine API is down
     */
    public function export(Project $project, ?DateTimeImmutable $now = null): ProjectExport
    {
        $root = self::slug($project->name, 'project-' . $project->id);
        $files = $this->files($project, $now ?? new DateTimeImmutable());

        return new ProjectExport($root . '.zip', self::zip($root, $files));
    }

    /**
     * The files of the export, path inside the top folder => contents.
     *
     * @return array<string, string>
     * @throws EngineUnavailable
     */
    public function files(Project $project, DateTimeImmutable $now): array
    {
        $runtimes = [];
        $runtime = function (string $target) use (&$runtimes): Runtime {
            return $runtimes[$target] ??= $this->engine->runtime($target);
        };

        $files = [];
        $copybooks = [];
        foreach ($this->copybooks->sources($project->id) as $name => $source) {
            $path = 'copybooks/' . self::slug($name, 'copybook') . '.cpy';
            $files[$path] = $source;
            $copybooks[] = ['name' => $name, 'file' => $path, 'sha256' => hash('sha256', $source)];
        }

        $programs = [];
        $checks = [];
        $taken = ['copybooks' => true];
        foreach ($this->programs->forProject($project->id) as $program) {
            $folder = self::slug($program->name, 'program-' . $program->id);
            if (isset($taken[strtolower($folder)])) {
                $folder .= '-' . $program->id;
            }
            $taken[strtolower($folder)] = true;
            [$entry, $programFiles, $programChecks] = $this->program($program, $folder, $runtime);
            $files += $programFiles;
            $programs[] = $entry;
            $checks = [...$checks, ...$programChecks];
        }

        $usedRuntimes = [];
        foreach ($runtimes as $target => $file) {
            $usedRuntimes[$target] = ['file' => $file->fileName, 'sha256' => $file->sha256];
        }
        $manifest = [
            'format' => self::FORMAT,
            'project' => $project->name,
            'exported_at' => $now->format(DATE_ATOM),
            'note' => 'Each exported translation printed exactly the reference output (what GnuCOBOL'
                . ' printed for the original program) on every test case listed with it.',
            'runtimes' => (object) $usedRuntimes,
            'copybooks' => $copybooks,
            'programs' => $programs,
        ];
        $files['manifest.json'] = json_encode(
            $manifest,
            JSON_THROW_ON_ERROR | JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE,
        ) . "\n";
        $files['run_tests.sh'] = self::runTests($checks);
        $files['README.md'] = self::readme($project, $now, $programs, $copybooks !== []);
        ksort($files, SORT_STRING);

        return $files;
    }

    /**
     * @param callable(string): Runtime $runtime
     * @return array{0: array<string, mixed>, 1: array<string, string>, 2: list<array{string, string, string}>}
     */
    private function program(Program $program, string $folder, callable $runtime): array
    {
        $files = ["{$folder}/cobol/program.cbl" => $program->source];
        $inputs = $this->programs->inputs($program->id);
        $references = null; // case name => reference output, from the first translation exported
        $translations = [];
        $checks = [];
        foreach (self::TARGETS as $target => [$label, $extension]) {
            $translation = $this->results->latestPassedTranslation($program->id, $target);
            if ($translation === null) {
                $latest = $this->results->latestTranslation($program->id, $target);
                $translations[$target] = [
                    'status' => 'not_translated',
                    'reason' => $latest === null
                        ? "not translated to {$label} yet"
                        : "no translation to {$label} has passed its tests yet",
                ];
                continue;
            }
            $file = $runtime($target);
            $reason = self::leftOut($translation, $file, array_keys($inputs), $references);
            if ($reason !== null) {
                $translations[$target] = ['status' => 'left_out', 'reason' => $reason, 'translation_id' => $translation->id];
                continue;
            }
            $references ??= self::references($translation->runs);
            $script = "{$folder}/{$target}/program.{$extension}";
            $files[$script] = (string) $translation->code;
            $files["{$folder}/{$target}/{$file->fileName}"] = $file->source;
            $checks[] = [$target, $script, "{$folder}/tests"];
            $translations[$target] = [
                'status' => 'exported',
                'file' => substr($script, strlen($folder) + 1),
                'sha256' => hash('sha256', (string) $translation->code),
                'translation_id' => $translation->id,
                'model' => $translation->model,
                'mode' => $translation->mode,
                'prompt' => $translation->promptName . '@v' . $translation->promptVersion,
                'attempts' => $translation->attempts,
                'translated_at' => $translation->createdAt->format(DATE_ATOM),
                'runtime_sha256' => $file->sha256,
                'cases_passed' => count($translation->runs),
            ];
        }

        $tests = [];
        if ($references !== null) {
            $caseFolders = [];
            foreach ($inputs as $case => $input) {
                $caseFolder = self::slug($case, 'case');
                if (isset($caseFolders[strtolower($caseFolder)])) {
                    $caseFolder .= '-' . (count($caseFolders) + 1);
                }
                $caseFolders[strtolower($caseFolder)] = true;
                $files["{$folder}/tests/{$caseFolder}/input.txt"] = $input;
                $files["{$folder}/tests/{$caseFolder}/expected_output.txt"] = $references[$case];
                $tests[] = ['case' => $case, 'folder' => "tests/{$caseFolder}"];
            }
        }

        $entry = [
            'name' => $program->name,
            'folder' => $folder,
            'cobol' => ['file' => 'cobol/program.cbl', 'sha256' => hash('sha256', $program->source)],
            'tests' => $tests,
            'translations' => $translations,
        ];

        return [$entry, $files, $checks];
    }

    /**
     * Why a passed translation cannot go into the export, or null when it can.
     *
     * @param list<string> $cases the program's test case names
     * @param array<string, string>|null $references the reference outputs already exported
     */
    private static function leftOut(Translation $translation, Runtime $runtime, array $cases, ?array $references): ?string
    {
        if ($translation->code === null) {
            return 'no code was stored with it';
        }
        if ($translation->runtimeSha256 !== $runtime->sha256) {
            return "it passed with another {$runtime->fileName} than the engine has now; translate it again";
        }
        $run = array_map(static fn (TestRun $r): string => $r->caseName, $translation->runs);
        $passed = array_filter($translation->runs, static fn (TestRun $r): bool => $r->passed);
        sort($run);
        if ($cases === [] || $run !== $cases || count($passed) !== count($cases)) {
            return 'its test runs do not cover every test case of the program';
        }
        if ($references !== null && self::references($translation->runs) !== $references) {
            return 'its reference output differs from the other target\'s';
        }

        return null;
    }

    /**
     * @param list<TestRun> $runs
     * @return array<string, string> case name => reference output
     */
    private static function references(array $runs): array
    {
        $references = [];
        foreach ($runs as $run) {
            $references[$run->caseName] = $run->reference;
        }
        ksort($references, SORT_STRING);

        return $references;
    }

    /** @param list<array{string, string, string}> $checks target, script, tests folder */
    private static function runTests(array $checks): string
    {
        $lines = [];
        foreach ($checks as [$target, $script, $tests]) {
            $lines[] = sprintf('check %s "%s" %s %s', $target, self::TARGETS[$target][2], $script, $tests);
        }
        $calls = $lines === [] ? '' : implode("\n", $lines) . "\n";

        return <<<SH
            #!/bin/sh
            # Runs each exported translation on its test inputs and compares what it
            # prints with the reference output: what GnuCOBOL printed for the original
            # program. Needs python3 (3.12 or newer) for the Python translations and php
            # (8.3 or newer, with bcmath) for the PHP ones.
            #
            # This runs the translated code on this machine. README.md shows how to run
            # it in a container instead.
            #
            #   sh run_tests.sh           every translation
            #   sh run_tests.sh python    one target only (python or php)
            set -u
            cd "\$(dirname "\$0")" || exit 2
            only=\${1:-}
            passed=0
            failed=0

            check() { # target, interpreter command, script, tests folder
                if [ -n "\$only" ] && [ "\$only" != "\$1" ]; then
                    return
                fi
                for case_dir in "\$4"/*/; do
                    case_dir=\${case_dir%/}
                    expected=\$(mktemp)
                    actual=\$(mktemp)
                    sed 's/\\r\$//' "\$case_dir/expected_output.txt" > "\$expected"
                    \$2 "\$3" < "\$case_dir/input.txt" | sed 's/\\r\$//' > "\$actual"
                    if cmp -s "\$expected" "\$actual"; then
                        passed=\$((passed + 1))
                        echo "PASS \$3 \${case_dir##*/}"
                    else
                        failed=\$((failed + 1))
                        echo "FAIL \$3 \${case_dir##*/}"
                        diff -u "\$expected" "\$actual" | sed 's/^/    /'
                    fi
                    rm -f "\$expected" "\$actual"
                done
            }

            {$calls}
            echo "\$passed passed, \$failed failed"
            [ "\$failed" -eq 0 ]

            SH;
    }

    /** @param list<array<string, mixed>> $programs the manifest entries */
    private static function readme(Project $project, DateTimeImmutable $now, array $programs, bool $copybooks): string
    {
        $cell = static fn (string $text): string => str_replace(['|', "\n"], ['\\|', ' '], $text);
        $rows = [];
        $exported = 0;
        foreach ($programs as $program) {
            $cells = [$cell((string) $program['name']), '`' . $program['folder'] . '/`'];
            /** @var array<string, array<string, mixed>> $translations */
            $translations = $program['translations'];
            foreach (array_keys(self::TARGETS) as $target) {
                $t = $translations[$target];
                if ($t['status'] === 'exported') {
                    $exported++;
                    $cells[] = 'passed ' . $t['cases_passed'] . ' of ' . $t['cases_passed'] . ' cases';
                } else {
                    $cells[] = ($t['status'] === 'left_out' ? 'left out: ' : '') . $cell((string) $t['reason']);
                }
            }
            $rows[] = '| ' . implode(' | ', $cells) . ' |';
        }
        $table = $rows === []
            ? 'This project has no programs.'
            : "| Program | Folder | Python | PHP |\n|---|---|---|---|\n" . implode("\n", $rows);
        $include = $copybooks ? ' -I ../copybooks' : '';
        $copybookNote = $copybooks ? ', and `copybooks/` with the copybooks it may COPY' : '';
        $title = $cell($project->name);
        $date = $now->format('Y-m-d');

        return <<<MD
            # {$title}: translated from COBOL

            Exported by cobol-modernizer on {$date}, with {$exported} translation(s).

            Only translations that passed their equivalence tests are here: on every test
            case each one printed exactly what GnuCOBOL printed for the original program.
            That proves them for these inputs, not for every input.

            {$table}

            ## What is where

            - `<program>/cobol/program.cbl`: the original COBOL{$copybookNote}
            - `<program>/python/program.py`, `<program>/php/program.php`: the translations,
              each next to `cobol_runtime`, which holds the COBOL rules (field sizes,
              truncation, ROUNDED, editing). Keep the two files together.
            - `<program>/tests/<case>/`: `input.txt` and `expected_output.txt`, the
              reference output the translations passed against
            - `manifest.json`: every file with its SHA-256, and the model, mode, prompt
              version and test result of each translation
            - `run_tests.sh`: runs every translation on its test cases again

            Numbers are never floats: `decimal.Decimal` in Python, `bcmath` strings in PHP.

            ## Running the tests

            `run_tests.sh` runs the translated code on your machine. It needs python3
            3.12 or newer, and php 8.3 or newer with bcmath:

                sh run_tests.sh             # every translation
                sh run_tests.sh python      # one target

            To run them in a container instead:

                docker run --rm -v "\$PWD":/x -w /x python:3.12-slim sh run_tests.sh python
                docker run --rm -v "\$PWD":/x -w /x php:8.3-cli \\
                    sh -c 'docker-php-ext-install bcmath >/dev/null && sh run_tests.sh php'

            ## Running the original

            With GnuCOBOL, from a program's folder:

                cobc -x{$include} -o program cobol/program.cbl
                ./program < tests/<case>/input.txt

            MD;
    }

    /** A path segment: letters, digits, - and _ only, at most 60 characters. */
    public static function slug(string $name, string $fallback): string
    {
        $slug = trim((string) preg_replace('/[^A-Za-z0-9_-]+/', '-', $name), '-_');
        $slug = rtrim(substr($slug, 0, 60), '-_');

        return $slug === '' ? $fallback : $slug;
    }

    /**
     * @param array<string, string> $files
     * @throws RuntimeException when the zip cannot be written
     */
    private static function zip(string $root, array $files): string
    {
        $path = tempnam(sys_get_temp_dir(), 'export');
        if ($path === false) {
            throw new RuntimeException('Cannot create a temporary file for the export.');
        }
        try {
            $zip = new ZipArchive();
            if ($zip->open($path, ZipArchive::OVERWRITE) !== true) {
                throw new RuntimeException('Cannot write the export zip.');
            }
            foreach ($files as $name => $contents) {
                $entry = "{$root}/{$name}";
                $zip->addFromString($entry, $contents);
                $mode = $name === 'run_tests.sh' ? 0o100755 : 0o100644;
                $zip->setExternalAttributesName($entry, ZipArchive::OPSYS_UNIX, $mode << 16);
            }
            if (!$zip->close()) {
                throw new RuntimeException('Cannot write the export zip.');
            }
            $bytes = file_get_contents($path);
            if ($bytes === false) {
                throw new RuntimeException('Cannot read the export zip back.');
            }

            return $bytes;
        } finally {
            @unlink($path);
        }
    }
}
