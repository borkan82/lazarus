<?php

declare(strict_types=1);

/**
 * @var App\Model\Program $program
 * @var App\Model\Project|null $project
 * @var list<string> $caseNames
 * @var list<App\Model\Job> $jobs
 * @var list<App\Model\Job> $active
 * @var App\Model\Explanation|null $explanation
 * @var array<string, App\Model\Translation|null> $translations
 * @var string $csrf
 * @var string|null $error
 */
$targetNames = ['python' => 'Python', 'php' => 'PHP'];
$time = static fn (?DateTimeImmutable $at): string => $at === null ? '' : $at->format('Y-m-d H:i:s');
?>
<div id="program" data-program-id="<?= e((string) $program->id) ?>" data-poll="<?= $active === [] ? '0' : '1' ?>">
<nav class="crumbs" aria-label="Breadcrumb">
    <a href="/">Projects</a> <span aria-hidden="true">/</span>
    <?php if ($project !== null) : ?>
        <a href="/projects/<?= e((string) $project->id) ?>"><?= e($project->name) ?></a> <span aria-hidden="true">/</span>
    <?php endif ?>
    <span><?= e($program->name) ?></span>
</nav>

<div class="page-head">
    <div>
        <h1><?= e($program->name) ?></h1>
        <p class="meta">
            <span><?= e((string) $program->loc) ?> lines</span>
            <span><?= e((string) count($caseNames)) ?> test case<?= count($caseNames) === 1 ? '' : 's' ?>
                (<?= e(implode(', ', $caseNames)) ?>)</span>
            <span>Uploaded <?= e($program->createdAt->format('Y-m-d H:i')) ?></span>
        </p>
    </div>
    <form class="page-actions actions" method="post" action="/programs/<?= e((string) $program->id) ?>/jobs">
        <input type="hidden" name="_csrf" value="<?= e($csrf) ?>">
        <button class="btn btn-secondary" type="submit" name="task" value="explain">Explain</button>
        <button class="btn btn-primary" type="submit" name="task" value="python"><?= icon('play') ?> Translate to Python</button>
        <button class="btn btn-primary" type="submit" name="task" value="php"><?= icon('play') ?> Translate to PHP</button>
    </form>
</div>
<?php if ($error !== null) : ?>
    <p class="alert" role="alert"><?= icon('alert') ?> <?= e($error) ?></p>
<?php endif ?>

<section class="card" id="jobs" aria-labelledby="jobs-title">
    <h2 id="jobs-title">Jobs</h2>
    <p class="hint">Jobs run one at a time, and only while the worker runs on the host (<code>make worker</code>).
        A translation can take several minutes. This page updates by itself while a job is queued or running.</p>
    <p class="hint" id="poll-note" hidden></p>

    <?php if ($jobs === []) : ?>
        <p class="muted">No jobs yet.</p>
    <?php else : ?>
        <div class="scroll">
        <table class="table">
            <thead><tr><th class="num">#</th><th>Job</th><th>Status</th><th>Queued</th><th>Finished</th></tr></thead>
            <tbody>
            <?php foreach ($jobs as $job) : ?>
                <tr data-job-id="<?= e((string) $job->id) ?>" data-status="<?= e($job->status) ?>">
                    <td class="num muted"><?= e((string) $job->id) ?></td>
                    <td><?= e($job->label()) ?></td>
                    <td><span class="status status-<?= e($job->status) ?>" data-field="status"><?= e($job->status) ?></span></td>
                    <td class="nowrap"><?= e($time($job->createdAt)) ?></td>
                    <td class="nowrap" data-field="finished"><?= e($time($job->finishedAt)) ?></td>
                </tr>
                <?php if ($job->error !== null) : ?>
                    <tr class="job-error"><td></td><td colspan="4"><pre><?= e($job->error) ?></pre></td></tr>
                <?php endif ?>
            <?php endforeach ?>
            </tbody>
        </table>
        </div>
    <?php endif ?>
</section>

<section class="panes" aria-label="Program and its results">
    <article class="card pane">
        <header class="pane-head"><h2>COBOL</h2><span class="badge">original</span></header>
        <pre class="code"><?= e($program->source) ?></pre>
    </article>

    <article class="card pane">
        <header class="pane-head">
            <h2>Explanation</h2>
            <?php if ($explanation !== null) : ?>
                <?php if ($explanation->passedChecks()) : ?>
                    <span class="badge badge-ok"><?= icon('check') ?> passed checks</span>
                <?php else : ?>
                    <span class="badge badge-bad"><?= icon('cross') ?> failed checks</span>
                <?php endif ?>
            <?php endif ?>
        </header>
        <?php if ($explanation === null) : ?>
            <p class="muted">Not explained yet.</p>
        <?php else : ?>
            <p class="hint"><?= e($explanation->model) ?> · prompt v<?= e((string) $explanation->promptVersion) ?></p>
            <p class="hint">The checks prove the explanation is complete (every paragraph) and names only things
                in the program. They do not prove it is correct.</p>
            <?php if ($explanation->problems !== []) : ?>
                <ul class="problems">
                    <?php foreach ($explanation->problems as $problem) : ?>
                        <li><?= e($problem) ?></li>
                    <?php endforeach ?>
                </ul>
            <?php endif ?>
            <p><?= e($explanation->summary) ?></p>
            <dl class="paragraphs">
                <?php foreach ($explanation->paragraphsInOrder($program->source) as $paragraph => $text) : ?>
                    <dt><?= e((string) $paragraph) ?></dt>
                    <dd><?= e($text) ?></dd>
                <?php endforeach ?>
            </dl>
        <?php endif ?>
    </article>

    <?php foreach ($translations as $target => $translation) : ?>
        <article class="card pane">
            <header class="pane-head">
                <h2><?= e($targetNames[$target] ?? $target) ?></h2>
                <?php if ($translation !== null) : ?>
                    <?php if ($translation->passed()) : ?>
                        <span class="badge badge-ok"><?= icon('check') ?> passed</span>
                    <?php else : ?>
                        <span class="badge badge-bad"><?= icon('cross') ?> failed</span>
                    <?php endif ?>
                <?php endif ?>
            </header>
            <?php if ($translation === null) : ?>
                <p class="muted">Not translated yet.</p>
            <?php else : ?>
                <p>
                    <?= e((string) $translation->passedRuns()) ?> of <?= e((string) count($translation->runs)) ?> cases ·
                    <a href="#tests-<?= e($target) ?>">test results</a>
                </p>
                <p class="hint">
                    <?= e($translation->model) ?> · <?= e($translation->promptName) ?> v<?= e((string) $translation->promptVersion) ?>
                    · <?= e($translation->mode) ?> mode · <?= e((string) $translation->attempts) ?>
                    attempt<?= $translation->attempts === 1 ? '' : 's' ?> · <?= e($translation->stopReason) ?>
                </p>
                <?php if ($translation->code === null) : ?>
                    <p class="muted">No code.</p>
                <?php else : ?>
                    <pre class="code"><?= e($translation->code) ?></pre>
                <?php endif ?>
            <?php endif ?>
        </article>
    <?php endforeach ?>
</section>

<?php foreach ($translations as $target => $translation) : ?>
    <?php if ($translation !== null) : ?>
        <section class="card" id="tests-<?= e($target) ?>" aria-labelledby="tests-<?= e($target) ?>-title">
            <h2 id="tests-<?= e($target) ?>-title">Test results: <?= e($targetNames[$target] ?? $target) ?></h2>
            <p class="hint">Each case compares the translation's output with the reference: what GnuCOBOL prints
                for the original program<?= $translation->runs === [] ? '' : ' (runs of the last attempt)' ?>.</p>
            <?php if ($translation->runs === []) : ?>
                <p class="muted">No test ran: <?= e($translation->stopReason) ?>.</p>
            <?php endif ?>
            <?php foreach ($translation->runs as $run) : ?>
                <details class="run"<?= $run->passed ? '' : ' open' ?>>
                    <summary>
                        <?php if ($run->passed) : ?>
                            <span class="badge badge-ok"><?= icon('check') ?> pass</span>
                        <?php else : ?>
                            <span class="badge badge-bad"><?= icon('cross') ?> fail</span>
                        <?php endif ?>
                        <span class="run-name"><?= e($run->caseName) ?></span> <span class="muted"><?= e((string) $run->durationMs) ?> ms</span>
                    </summary>
                    <?php if ($run->diff !== '') : ?>
                        <h3>Diff (reference → translation)</h3>
                        <pre class="code"><?= e($run->diff) ?></pre>
                    <?php endif ?>
                    <div class="outputs">
                        <div>
                            <h3>Reference (GnuCOBOL)</h3>
                            <pre class="code"><?= e(mb_scrub($run->reference, 'UTF-8')) ?></pre>
                        </div>
                        <div>
                            <h3>Translation</h3>
                            <pre class="code"><?= e(mb_scrub($run->actualOutput, 'UTF-8')) ?></pre>
                        </div>
                    </div>
                    <?php if ($run->stderr !== '') : ?>
                        <h3>Errors</h3>
                        <pre class="code"><?= e($run->stderr) ?></pre>
                    <?php endif ?>
                </details>
            <?php endforeach ?>
        </section>
    <?php endif ?>
<?php endforeach ?>
</div>
