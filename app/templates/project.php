<?php

declare(strict_types=1);

/**
 * @var App\Model\Project $project
 * @var list<App\Model\Program> $programs
 * @var list<App\Model\Copybook> $copybooks
 * @var array<int, array<string, string>> $statuses program id => target => status of its newest translation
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
$targetNames = ['python' => 'Python', 'php' => 'PHP'];
$plural = static fn (int $n, string $word): string => $n . ' ' . $word . ($n === 1 ? '' : 's');
?>
<nav class="crumbs" aria-label="Breadcrumb"><a href="/">Projects</a> <span aria-hidden="true">/</span> <span><?= e($project->name) ?></span></nav>

<div class="page-head">
    <div>
        <h1><?= e($project->name) ?></h1>
        <p class="meta">
            <span>Created <?= e($project->createdAt->format('M j, Y')) ?></span>
            <span><?= e($plural(count($programs), 'program')) ?></span>
            <span><?= e($plural(count($copybooks), 'copybook')) ?></span>
        </p>
    </div>
    <?php if ($programs !== []) : ?>
        <div class="page-actions">
            <a class="btn btn-primary" href="/projects/<?= e((string) $project->id) ?>/export" download><?= icon('download') ?> Download translations (zip)</a>
            <p class="hint">Only translations that passed their tests</p>
        </div>
    <?php endif ?>
</div>

<div class="split">
    <div class="stack">
        <section class="card card-accent" aria-labelledby="programs-title">
            <h2 id="programs-title">Programs</h2>
            <?php if ($programs === []) : ?>
                <div class="empty-state">
                    <?= icon('file') ?>
                    <p class="empty-title">No programs yet.</p>
                    <p class="muted">Upload a COBOL program with its test inputs to explain and translate it.</p>
                </div>
            <?php else : ?>
                <div class="scroll">
                <table class="table">
                    <thead><tr><th>Program</th><th class="num">Lines</th><th class="num">Test cases</th><th>Uploaded</th><th>Translations</th><th><span class="visually-hidden">Actions</span></th></tr></thead>
                    <tbody>
                    <?php foreach ($programs as $program) : ?>
                        <tr>
                            <td>
                                <span class="file-name"><?= icon('file') ?><a href="/programs/<?= e((string) $program->id) ?>"><?= e($program->name) ?></a></span>
                            </td>
                            <td class="num"><?= e((string) $program->loc) ?></td>
                            <td class="num"><?= e((string) $program->testCases) ?></td>
                            <td class="nowrap"><?= e($program->createdAt->format('Y-m-d H:i')) ?></td>
                            <td>
                                <span class="badges">
                                <?php foreach ($targetNames as $target => $targetName) : ?>
                                    <?php $status = $statuses[$program->id][$target] ?? null ?>
                                    <?php if ($status === null) : ?>
                                        <span class="badge badge-none" title="Not translated yet"><?= e($targetName) ?> –</span>
                                    <?php elseif ($status === 'passed') : ?>
                                        <span class="badge badge-ok" title="Newest translation passed every test case"><?= icon('check') ?> <?= e($targetName) ?></span>
                                    <?php else : ?>
                                        <span class="badge badge-bad" title="Newest translation failed its tests"><?= icon('cross') ?> <?= e($targetName) ?></span>
                                    <?php endif ?>
                                <?php endforeach ?>
                                </span>
                            </td>
                            <td class="row-actions"><a class="btn btn-ghost btn-sm" href="/programs/<?= e((string) $program->id) ?>"><?= icon('code') ?> Open</a></td>
                        </tr>
                    <?php endforeach ?>
                    </tbody>
                </table>
                </div>
                <p class="hint">The zip holds, for each program, the newest Python and PHP translation that passed its tests,
                    with the original COBOL, the copybooks, the test cases and <code>run_tests.sh</code>. Translations that
                    have not passed are listed in its README, never included.</p>
            <?php endif ?>
        </section>

        <section class="card" id="copybooks" aria-labelledby="copybooks-title">
            <h2 id="copybooks-title">Copybooks <span class="count"><?= e((string) count($copybooks)) ?></span></h2>
            <?php if ($copybooks === []) : ?>
                <div class="empty-state">
                    <?= icon('files') ?>
                    <p class="empty-title">No copybooks uploaded yet.</p>
                    <p class="muted">Upload the copybooks your programs COPY before the programs themselves.</p>
                </div>
            <?php else : ?>
                <div class="scroll">
                <table class="table">
                    <thead><tr><th>Copybook</th><th class="num">Lines</th><th>Uploaded</th></tr></thead>
                    <tbody>
                    <?php foreach ($copybooks as $copybook) : ?>
                        <tr>
                            <td><span class="file-name"><?= icon('file') ?><code><?= e($copybook->name) ?></code></span></td>
                            <td class="num"><?= e((string) $copybook->loc) ?></td>
                            <td class="nowrap"><?= e($copybook->createdAt->format('Y-m-d H:i')) ?></td>
                        </tr>
                    <?php endforeach ?>
                    </tbody>
                </table>
                </div>
            <?php endif ?>
        </section>
    </div>

    <aside class="stack">
        <form class="card form" method="post" action="/projects/<?= e((string) $project->id) ?>/programs" enctype="multipart/form-data">
            <input type="hidden" name="_csrf" value="<?= e($csrf) ?>">
            <div>
                <h2>Upload a program</h2>
                <p class="card-sub">Explain and translate COBOL, proven by its test inputs</p>
            </div>

            <label class="drop" for="source">
                <span class="drop-icon"><?= icon('upload') ?></span>
                <span class="drop-body">
                    <span class="drop-title">COBOL source file</span>
                    <span class="drop-hint"><?= e(implode(', ', $dotted($extensions))) ?> · at most 256 KB</span>
                    <span class="drop-hint">Drag and drop a file or <span class="link">browse</span></span>
                    <span class="drop-files" data-files-for="source" aria-live="polite"></span>
                </span>
                <input class="drop-input" id="source" name="source" type="file" accept="<?= e($accept) ?>" required>
            </label>

            <label class="drop" for="inputs">
                <span class="drop-icon"><?= icon('files') ?></span>
                <span class="drop-body">
                    <span class="drop-title">Test inputs</span>
                    <span class="drop-hint">One file per test case, one ACCEPT per line ·
                        1–<?= e((string) $maxCases) ?> files of at most 64 KB</span>
                    <span class="drop-hint">Drag and drop files or <span class="link">browse</span></span>
                    <span class="drop-files" data-files-for="inputs" aria-live="polite"></span>
                </span>
                <input class="drop-input" id="inputs" name="inputs[]" type="file" multiple required>
            </label>
            <p class="hint">The reference output of each case is what GnuCOBOL prints for the original program; a
                translation passes only when it prints the same. Only ACCEPT and DISPLAY are supported for now (no files).</p>

            <div class="field">
                <label for="name">Program name <span class="muted">(optional)</span></label>
                <input id="name" name="name" maxlength="100" value="<?= e($name) ?>" placeholder="Default: the PROGRAM-ID">
            </div>

            <?php if ($error !== null) : ?>
                <p class="alert" role="alert"><?= icon('alert') ?> <?= e($error) ?></p>
            <?php endif ?>
            <button class="btn btn-primary btn-block" type="submit"><?= icon('upload') ?> Upload</button>
        </form>

        <form class="card form" method="post" action="/projects/<?= e((string) $project->id) ?>/copybooks" enctype="multipart/form-data">
            <input type="hidden" name="_csrf" value="<?= e($csrf) ?>">
            <div>
                <h2>Upload copybooks</h2>
                <p class="card-sub">The COPY dependencies of this project's programs</p>
            </div>

            <label class="drop" for="copybook-files">
                <span class="drop-icon"><?= icon('file') ?></span>
                <span class="drop-body">
                    <span class="drop-title">Copybook files</span>
                    <span class="drop-hint"><?= e(implode(', ', $dotted($copybookExtensions))) ?> · at most 256 KB each,
                        <?= e((string) $maxCopybooks) ?> per project</span>
                    <span class="drop-hint">Drag and drop files or <span class="link">browse</span></span>
                    <span class="drop-files" data-files-for="copybook-files" aria-live="polite"></span>
                </span>
                <input class="drop-input" id="copybook-files" name="copybooks[]" type="file" accept="<?= e($copybookAccept) ?>" multiple required>
            </label>
            <p class="hint">The file name is the name a program COPYs: <code>CUSTREC.cpy</code> answers
                <code>COPY CUSTREC.</code> (in any case). Only the plain <code>COPY name.</code> is supported
                (no REPLACING), and a copybook cannot be replaced once uploaded.</p>

            <?php if ($copybookError !== null) : ?>
                <p class="alert" role="alert"><?= icon('alert') ?> <?= e($copybookError) ?></p>
            <?php endif ?>
            <button class="btn btn-secondary btn-block" type="submit"><?= icon('upload') ?> Upload copybooks</button>
        </form>
    </aside>
</div>
