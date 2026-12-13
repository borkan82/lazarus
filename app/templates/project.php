<?php

declare(strict_types=1);

/**
 * @var App\Model\Project $project
 * @var list<App\Model\Program> $programs
 * @var list<App\Model\Copybook> $copybooks
 * @var string $csrf
 * @var string|null $error
 * @var string|null $copybookError
 * @var string $name
 * @var list<string> $extensions
 * @var list<string> $copybookExtensions
 * @var int $maxCases
 * @var int $maxCopybooks
 */
$dotted = static fn (array $exts): array => array_map(static fn (string $ext): string => '.' . $ext, $exts);
$accept = implode(',', $dotted($extensions));
$copybookAccept = implode(',', $dotted($copybookExtensions));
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

<?php if ($programs !== []) : ?>
    <p><a class="button" href="/projects/<?= e((string) $project->id) ?>/export" download>Download translations (zip)</a></p>
    <p class="hint">For each program, the newest Python and PHP translation that passed its tests, with
        the original COBOL, the copybooks, the test cases and <code>run_tests.sh</code>. Translations
        that have not passed are listed in its README, never included.</p>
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

<h2 id="copybooks">Copybooks</h2>
<?php if ($copybooks === []) : ?>
    <p class="muted">No copybooks. Upload the ones your programs COPY before the programs themselves.</p>
<?php else : ?>
    <table class="table">
        <thead><tr><th>Copybook</th><th>Lines</th><th>Uploaded</th></tr></thead>
        <tbody>
        <?php foreach ($copybooks as $copybook) : ?>
            <tr>
                <td><code><?= e($copybook->name) ?></code></td>
                <td class="num"><?= e((string) $copybook->loc) ?></td>
                <td><?= e($copybook->createdAt->format('Y-m-d H:i')) ?></td>
            </tr>
        <?php endforeach ?>
        </tbody>
    </table>
<?php endif ?>

<form class="card" method="post" action="/projects/<?= e((string) $project->id) ?>/copybooks" enctype="multipart/form-data">
    <input type="hidden" name="_csrf" value="<?= e($csrf) ?>">
    <h2>Upload copybooks</h2>

    <label for="copybook-files">Copybook files</label>
    <input id="copybook-files" name="copybooks[]" type="file" accept="<?= e($copybookAccept) ?>" multiple required>
    <p class="hint">The file name is the name a program COPYs: <code>CUSTREC.cpy</code> answers
        <code>COPY CUSTREC.</code> (in any case). <?= e(implode(', ', $dotted($copybookExtensions))) ?>,
        at most 256 KB each and <?= e((string) $maxCopybooks) ?> per project. Every program in this
        project can use them. Only the plain <code>COPY name.</code> is supported (no REPLACING),
        and a copybook cannot be replaced once uploaded.</p>

    <?php if ($copybookError !== null) : ?>
        <p class="error" role="alert"><?= e($copybookError) ?></p>
    <?php endif ?>
    <button type="submit">Upload copybooks</button>
</form>
