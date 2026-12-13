<?php

declare(strict_types=1);

/*
 * Loads the repo's samples into the "Demo samples" project:
 * php bin/import-samples.php [SAMPLES_DIR] (default /samples).
 * make import-samples runs it in a one-off app container with samples/
 * mounted read-only at /samples. Safe to run again: programs and copybooks
 * already in the project are left alone.
 */

use App\Config;
use App\Database;
use App\Repository\CopybookRepository;
use App\Repository\ProgramRepository;
use App\Repository\ProjectRepository;
use App\Service\HttpEngineClient;
use App\Service\SampleImport;
use App\Service\SampleImporter;
use App\Service\ValidationError;

require dirname(__DIR__) . '/vendor/autoload.php';

$dir = rtrim($argv[1] ?? '/samples', '/');
$config = Config::fromEnvironment(getenv());
$db = new Database($config);
$importer = new SampleImporter(
    new ProjectRepository($db),
    new ProgramRepository($db),
    new CopybookRepository($db),
    new HttpEngineClient($config->engineApiUrl),
);

try {
    $report = $importer->import($dir);
} catch (ValidationError $error) {
    fwrite(STDERR, 'Nothing imported. ' . $error->getMessage() . "\n");
    exit(1);
}

$changed = false;
foreach ($report as $sample) {
    $note = match ($sample->status) {
        SampleImport::IMPORTED => "imported ({$sample->cases} test cases)",
        SampleImport::UNCHANGED => 'already imported',
        SampleImport::CHANGED => 'already imported, but samples/ has a different source now: left as it was',
    };
    $changed = $changed || $sample->status === SampleImport::CHANGED;
    printf("%-14s %s\n", $sample->name, $note);
}
printf("\nProject \"%s\": http://127.0.0.1:%s/projects/%d\n", SampleImporter::PROJECT, getenv('APP_PORT') ?: '8080', (int) $importer->project());
if ($changed) {
    echo "To load the new source, delete the program or the project in the database and run this again.\n";
}
