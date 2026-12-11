<?php

declare(strict_types=1);

/**
 * @var App\Model\Project $project
 * @var list<App\Model\Program> $programs
 * @var string $csrf
 * @var string|null $error
 * @var string $name
 * @var list<string> $extensions
 * @var int $maxCases
 */
$accept = implode(',', array_map(static fn (string $ext): string => '.' . $ext, $extensions));
?>
<p class="crumbs"><a href="/">Projects</a> /</p>
<h1><?= e($project->name) ?></h1>

<h2>Programs</h2>
<?php if ($programs === []) : ?>
    <p class="muted">No programs yet. Upload one below.</p>
<?php else : ?>
    <table class="table">
        <thead><tr><th>Program</th><th>Lines</th><th>Test cases</th><th>Uploaded</th></tr></thead>
        <tbody>
        <?php foreach ($programs as $program) : ?>
            <tr>
                <td><a href="/programs/<?= e((string) $program->id) ?>"><?= e($program->name) ?></a></td>
                <td class="num"><?= e((string) $program->loc) ?></td>
                <td class="num"><?= e((string) $program->testCases) ?></td>
                <td><?= e($program->createdAt->format('Y-m-d H:i')) ?></td>
            </tr>
        <?php endforeach ?>
        </tbody>
    </table>
<?php endif ?>

<form class="card" method="post" action="/projects/<?= e((string) $project->id) ?>/programs" enctype="multipart/form-data">
    <input type="hidden" name="_csrf" value="<?= e($csrf) ?>">
    <h2>Upload a program</h2>

    <label for="source">COBOL source</label>
    <input id="source" name="source" type="file" accept="<?= e($accept) ?>" required>
    <p class="hint"><?= e(implode(', ', array_map(static fn (string $ext): string => '.' . $ext, $extensions))) ?>, at most 256 KB.
        Only ACCEPT and DISPLAY are supported for now (no files).</p>

    <label for="inputs">Test inputs</label>
    <input id="inputs" name="inputs[]" type="file" multiple required>
    <p class="hint">One file per test case, read by the program as its input (one ACCEPT per line);
        at most <?= e((string) $maxCases) ?> files of 64 KB. The reference output of each case is what
        GnuCOBOL prints for the original program; a translation passes only when it prints the same.</p>

    <label for="name">Name <span class="muted">(optional, the PROGRAM-ID by default)</span></label>
    <input id="name" name="name" maxlength="100" value="<?= e($name) ?>">

    <?php if ($error !== null) : ?>
        <p class="error" role="alert"><?= e($error) ?></p>
    <?php endif ?>
    <button type="submit">Upload</button>
</form>
