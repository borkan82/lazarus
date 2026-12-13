<?php

declare(strict_types=1);

namespace App\Service;

use App\Http\UploadedFile;
use App\Repository\CopybookRepository;
use App\Repository\DuplicateName;
use App\Repository\ProgramRepository;

/**
 * Checks an uploaded program and its test inputs, then stores them. The
 * engine API parses the source with the worker's own rules, and with the
 * copybooks of the project, so a program the pipeline cannot handle (a
 * missing copybook included) is refused here, with the reason.
 */
final readonly class ProgramService
{
    public const EXTENSIONS = ['cbl', 'cob', 'cobol'];
    public const MAX_SOURCE_BYTES = 256 * 1024;
    public const MAX_INPUT_BYTES = 64 * 1024;
    /** PHP accepts 20 files per request (max_file_uploads); one is the program. */
    public const MAX_CASES = 16;
    public const MAX_NAME_LENGTH = 100;

    public function __construct(
        private ProgramRepository $programs,
        private CopybookRepository $copybooks,
        private EngineClient $engine,
    ) {
    }

    /**
     * @param list<UploadedFile> $inputs one file per test case, the stdin of the program
     * @return int the new program's id
     * @throws ValidationError
     */
    public function upload(int $projectId, ?UploadedFile $file, array $inputs, string $name = ''): int
    {
        if ($file === null) {
            throw new ValidationError('Choose a COBOL source file.');
        }
        $source = $this->source($file);
        try {
            $parsed = $this->engine->parse($source, $this->copybooks->sources($projectId));
        } catch (EngineUnavailable $error) {
            throw new ValidationError(
                'Could not check the program: ' . $error->getMessage() . ' Is engine-api running (make up)?'
            );
        }
        if (!$parsed->supported) {
            throw new ValidationError('This program cannot be translated yet: ' . ($parsed->error ?? 'unknown reason'));
        }
        $name = $this->name($name, $parsed->programId, $file->clientName);
        $cases = $this->cases($inputs);
        try {
            return $this->programs->create($projectId, $name, $source, $cases);
        } catch (DuplicateName) {
            throw new ValidationError("This project already has a program named \"{$name}\". Give it another name.");
        }
    }

    /** @throws ValidationError */
    private function source(UploadedFile $file): string
    {
        $what = 'The program file';
        self::checkUpload($file, $what, self::MAX_SOURCE_BYTES);
        $extension = strtolower(pathinfo($file->clientName, PATHINFO_EXTENSION));
        if (!in_array($extension, self::EXTENSIONS, true)) {
            throw new ValidationError('The program file must end in .' . implode(', .', self::EXTENSIONS) . '.');
        }
        $source = $file->contents();
        if (strlen($source) > self::MAX_SOURCE_BYTES) {
            throw new ValidationError(self::tooLarge($what, self::MAX_SOURCE_BYTES));
        }
        if (trim($source) === '') {
            throw new ValidationError('The program file is empty.');
        }
        if (!mb_check_encoding($source, 'UTF-8') || str_contains($source, "\0")) {
            throw new ValidationError('The program file must be text (UTF-8 or ASCII).');
        }

        return $source;
    }

    /**
     * @param list<UploadedFile> $inputs
     * @return list<array{name: string, input: string, expected: null}>
     * @throws ValidationError
     */
    private function cases(array $inputs): array
    {
        if ($inputs === []) {
            throw new ValidationError(
                'Add at least one test input: a file with what the program reads (ACCEPT), one line per value.'
            );
        }
        if (count($inputs) > self::MAX_CASES) {
            throw new ValidationError('At most ' . self::MAX_CASES . ' test inputs per program.');
        }
        $cases = [];
        $taken = [];
        foreach ($inputs as $i => $input) {
            $what = "Test input \"{$input->clientName}\"";
            self::checkUpload($input, $what, self::MAX_INPUT_BYTES);
            $data = $input->contents();
            if (strlen($data) > self::MAX_INPUT_BYTES) {
                throw new ValidationError(self::tooLarge($what, self::MAX_INPUT_BYTES));
            }
            $name = self::caseName($input->clientName, $i + 1);
            $unique = $name;
            for ($n = 2; isset($taken[strtolower($unique)]); ++$n) {
                $unique = "{$name}-{$n}";
            }
            $taken[strtolower($unique)] = true;
            // No expected output: the reference is what GnuCOBOL prints for the original.
            $cases[] = ['name' => $unique, 'input' => $data, 'expected' => null];
        }

        return $cases;
    }

    /** A file name made into a safe case name: letters, digits, - and _. */
    public static function caseName(string $clientName, int $position): string
    {
        $base = pathinfo($clientName, PATHINFO_FILENAME);
        $name = trim((string) preg_replace('/[^A-Za-z0-9_-]+/', '-', $base), '-_');
        $name = substr($name, 0, 60);

        return $name === '' ? sprintf('case-%02d', $position) : $name;
    }

    /** @throws ValidationError */
    private function name(string $given, ?string $programId, string $clientName): string
    {
        $name = trim((string) preg_replace('/\s+/u', ' ', $given));
        if ($name === '') {
            $name = $programId ?? pathinfo($clientName, PATHINFO_FILENAME);
        }
        if ($name === '') {
            throw new ValidationError('Give the program a name.');
        }
        if (mb_strlen($name) > self::MAX_NAME_LENGTH) {
            throw new ValidationError('A program name has at most ' . self::MAX_NAME_LENGTH . ' characters.');
        }

        return $name;
    }

    /** @throws ValidationError */
    private static function checkUpload(UploadedFile $file, string $what, int $limit): void
    {
        if ($file->error === UPLOAD_ERR_INI_SIZE || $file->error === UPLOAD_ERR_FORM_SIZE || $file->size > $limit) {
            throw new ValidationError(self::tooLarge($what, $limit));
        }
        if (!$file->ok()) {
            throw new ValidationError("{$what} did not upload completely. Try again.");
        }
    }

    private static function tooLarge(string $what, int $limit): string
    {
        return sprintf('%s is larger than %d KB.', $what, intdiv($limit, 1024));
    }
}
