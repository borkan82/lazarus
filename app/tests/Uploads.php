<?php

declare(strict_types=1);

namespace App\Tests;

use App\Http\UploadedFile;
use RuntimeException;

/** Uploaded files backed by temporary files, removed by cleanup(). */
final class Uploads
{
    public const HELLO = <<<'COBOL'
               IDENTIFICATION DIVISION.
               PROGRAM-ID. HELLO.
              * a <b>comment</b> & more
               DATA DIVISION.
               WORKING-STORAGE SECTION.
               01 WS-NAME PIC X(10).
               PROCEDURE DIVISION.
               MAIN-PARA.
                   ACCEPT WS-NAME
                   DISPLAY 'HELLO ' WS-NAME
                   STOP RUN.

        COBOL;

    /** @var list<string> */
    private array $paths = [];

    public function file(string $clientName, string $contents, int $error = UPLOAD_ERR_OK): UploadedFile
    {
        $path = tempnam(sys_get_temp_dir(), 'upload');
        if ($path === false) {
            throw new RuntimeException('no temporary file');
        }
        file_put_contents($path, $contents);
        $this->paths[] = $path;

        return new UploadedFile($clientName, $path, strlen($contents), $error);
    }

    public function cleanup(): void
    {
        foreach ($this->paths as $path) {
            @unlink($path);
        }
        $this->paths = [];
    }
}
