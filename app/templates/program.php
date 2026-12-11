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
<p class="crumbs">
    <a href="/">Projects</a> /
    <?php if ($project !== null) : ?>
        <a href="/projects/<?= e((string) $project->id) ?>"><?= e($project->name) ?></a> /
    <?php endif ?>
</p>
<h1><?= e($program->name) ?></h1>
<p class="muted">
    <?= e((string) $program->loc) ?> lines ·
    <?= e((string) count($caseNames)) ?> test case<?= count($caseNames) === 1 ? '' : 's' ?>
    (<?= e(implode(', ', $caseNames)) ?>) ·
    uploaded <?= e($program->createdAt->format('Y-m-d H:i')) ?>
</p>

<section id="jobs">
    <h2>Jobs</h2>
    <form class="actions" method="post" action="/programs/<?= e((string) $program->id) ?>/jobs">
        <input type="hidden" name="_csrf" value="<?= e($csrf) ?>">
        <button type="submit" name="task" value="explain">Explain</button>
        <button type="submit" name="task" value="python">Translate to Python</button>
        <button type="submit" name="task" value="php">Translate to PHP</button>
    </form>
    <?php if ($error !== null) : ?>
        <p class="error" role="alert"><?= e($error) ?></p>
    <?php endif ?>
    <p class="hint">Jobs run one at a time, and only while the worker runs on the host (<code>make worker</code>).
        A translation can take several minutes. This page updates by itself while a job is queued or running.</p>
    <p class="hint" id="poll-note" hidden></p>

    <?php if ($jobs === []) : ?>
        <p class="muted">No jobs yet.</p>
    <?php else : ?>
        <table class="table">
            <thead><tr><th>#</th><th>Job</th><th>Status</th><th>Queued</th><th>Finished</th></tr></thead>
            <tbody>
            <?php foreach ($jobs as $job) : ?>
                <tr data-job-id="<?= e((string) $job->id) ?>" data-status="<?= e($job->status) ?>">
                    <td class="num"><?= e((string) $job->id) ?></td>
                    <td><?= e($job->label()) ?></td>
                    <td><span class="status status-<?= e($job->status) ?>" data-field="status"><?= e($job->status) ?></span></td>
                    <td><?= e($time($job->createdAt)) ?></td>
                    <td data-field="finished"><?= e($time($job->finishedAt)) ?></td>
                </tr>
                <?php if ($job->error !== null) : ?>
                    <tr class="job-error"><td></td><td colspan="4"><pre><?= e($job->error) ?></pre></td></tr>
                <?php endif ?>
            <?php endforeach ?>
            </tbody>
        </table>
    <?php endif ?>
</section>

<section class="panes">
    <article class="pane">
        <h2>COBOL</h2>
        <pre class="code"><?= e($program->source) ?></pre>
    </article>

    <article class="pane">
        <h2>Explanation</h2>
        <?php if ($explanation === null) : ?>
            <p class="muted">Not explained yet.</p>
        <?php else : ?>
            <p>
                <?php if ($explanation->passedChecks()) : ?>
                    <span class="badge badge-ok">passed checks</span>
                <?php else : ?>
                    <span class="badge badge-bad">failed checks</span>
                <?php endif ?>
                <span class="muted"><?= e($explanation->model) ?> · prompt v<?= e((string) $explanation->promptVersion) ?></span>
            </p>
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
        <article class="pane">
            <h2><?= e($targetNames[$target] ?? $target) ?></h2>
            <?php if ($translation === null) : ?>
                <p class="muted">Not translated yet.</p>
            <?php else : ?>
                <p>
                    <?php if ($translation->passed()) : ?>
                        <span class="badge badge-ok">passed</span>
                    <?php else : ?>
                        <span class="badge badge-bad">failed</span>
                    <?php endif ?>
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
        <section id="tests-<?= e($target) ?>">
            <h2>Test results: <?= e($targetNames[$target] ?? $target) ?></h2>
            <p class="hint">Each case compares the translation's output with the reference: what GnuCOBOL prints
                for the original program<?= $translation->runs === [] ? '' : ' (runs of the last attempt)' ?>.</p>
            <?php if ($translation->runs === []) : ?>
                <p class="muted">No test ran: <?= e($translation->stopReason) ?>.</p>
            <?php endif ?>
            <?php foreach ($translation->runs as $run) : ?>
                <details class="run"<?= $run->passed ? '' : ' open' ?>>
                    <summary>
                        <span class="badge <?= $run->passed ? 'badge-ok' : 'badge-bad' ?>"><?= $run->passed ? 'pass' : 'fail' ?></span>
                        <?= e($run->caseName) ?> <span class="muted"><?= e((string) $run->durationMs) ?> ms</span>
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
