<?php

declare(strict_types=1);

namespace App\Service;

use App\Http\UploadedFile;
use App\Repository\CopybookRepository;
use App\Repository\DuplicateName;

/**
 * Checks uploaded copybooks and stores them in their project. The file name
 * without its extension is the name a program COPYs; names are matched
 * without regard to case, as the engine does.
 *
 * A name the project already has is refused, not replaced: programs already
 * stored were checked against the copybook as it was.
 */
final readonly class CopybookService
{
    public const EXTENSIONS = ['cpy', 'cbl', 'cob', 'copy'];
    public const MAX_BYTES = 256 * 1024;
    /** As engine-api's MAX_COPYBOOKS: it reads at most this many with a program. */
    public const MAX_PER_PROJECT = 64;
    /** A COBOL word: letters, digits and inner hyphens, at most 31 (as migration 003). */
    public const NAME_PATTERN = '/^[A-Za-z0-9](?:[A-Za-z0-9-]{0,29}[A-Za-z0-9])?$/';

    public function __construct(private CopybookRepository $copybooks)
    {
    }

    /**
     * @param list<UploadedFile> $files
     * @return list<string> the names stored
     * @throws ValidationError
     */
    public function upload(int $projectId, array $files): array
    {
        if ($files === []) {
            throw new ValidationError('Choose one or more copybook files.');
        }
        $existing = array_map('strval', array_keys($this->copybooks->sources($projectId)));
        if (count($existing) + count($files) > self::MAX_PER_PROJECT) {
            throw new ValidationError('A project has at most ' . self::MAX_PER_PROJECT . ' copybooks.');
        }
        $taken = [];
        foreach ($existing as $name) {
            $taken[strtoupper($name)] = true;
        }
        $new = [];
        foreach ($files as $file) {
            $name = self::name($file->clientName);
            if (isset($taken[strtoupper($name)])) {
                throw new ValidationError(
                    "This project already has a copybook named {$name}. Copybooks are not replaced,"
                    . ' because the programs stored so far were checked against it.'
                );
            }
            $taken[strtoupper($name)] = true;
            $new[$name] = self::contents($file, $name);
        }
        try {
            $this->copybooks->create($projectId, $new);
        } catch (DuplicateName $error) {
            throw new ValidationError("This project already has a copybook named {$error->name}.");
        }

        return array_map('strval', array_keys($new));
    }

    /** @throws ValidationError */
    public static function name(string $clientName): string
    {
        $extension = strtolower(pathinfo($clientName, PATHINFO_EXTENSION));
        if (!in_array($extension, self::EXTENSIONS, true)) {
            throw new ValidationError(
                "The copybook \"{$clientName}\" must end in ." . implode(', .', self::EXTENSIONS) . '.'
            );
        }
        $name = pathinfo($clientName, PATHINFO_FILENAME);
        if (preg_match(self::NAME_PATTERN, $name) !== 1) {
            throw new ValidationError(
                "\"{$clientName}\": a copybook name is what COPY names, so letters, digits and"
                . ' inner hyphens only, at most 31 characters.'
            );
        }

        return $name;
    }

    /** @throws ValidationError */
    private static function contents(UploadedFile $file, string $name): string
    {
        $limit = sprintf('The copybook %s is larger than %d KB.', $name, intdiv(self::MAX_BYTES, 1024));
        if ($file->error === UPLOAD_ERR_INI_SIZE || $file->error === UPLOAD_ERR_FORM_SIZE || $file->size > self::MAX_BYTES) {
            throw new ValidationError($limit);
        }
        if (!$file->ok()) {
            throw new ValidationError("The copybook {$name} did not upload completely. Try again.");
        }
        $source = $file->contents();
        if (strlen($source) > self::MAX_BYTES) {
            throw new ValidationError($limit);
        }
        if (trim($source) === '') {
            throw new ValidationError("The copybook {$name} is empty.");
        }
        if (!mb_check_encoding($source, 'UTF-8') || str_contains($source, "\0")) {
            throw new ValidationError("The copybook {$name} must be text (UTF-8 or ASCII).");
        }

        return $source;
    }
}
