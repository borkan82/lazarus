<?php

declare(strict_types=1);

/**
 * @var App\Service\BenchmarkReport $report
 */
$run = $report->run;
$targetNames = ['python' => 'Python', 'php' => 'PHP'];
$level = static function (int $passed, int $done): int {
    if ($done === 0 || $passed === 0) {
        return 0;
    }
    if ($passed === $done) {
        return 3;
    }

    return 2 * $passed >= $done ? 2 : 1;
};
$perRun = static fn (array $group): string => implode(' · ', array_map(
    static fn (array $r): string => "{$r['passed']}/{$r['done']}" . ($r['done'] < $group['pairs_per_run'] ? ' (unfinished)' : ''),
    $group['per_run'],
));
$cells = [];
foreach ($report->pairs as $pair) {
    $cells[$pair['model'] . "\0" . $pair['mode']][$pair['sample'] . "\0" . $pair['target']] = $pair;
}
?>
<div id="benchmark" data-benchmark-id="<?= e((string) $run->id) ?>">
<nav class="crumbs" aria-label="Breadcrumb"><a href="/benchmarks">Benchmarks</a> <span aria-hidden="true">/</span> <span><?= e($run->key) ?></span></nav>
<div class="page-head">
    <div>
        <h1>Benchmark <?= e($run->key) ?></h1>
    </div>
</div>
<section class="card">
<ul class="facts muted">
    <li>Models: <?= e(implode(', ', $run->models)) ?></li>
    <li>Modes: <?= e(implode(', ', $run->modes)) ?> · targets: <?= e(implode(', ', array_map(
        static fn (string $t): string => $targetNames[$t] ?? $t,
        $run->targets,
    ))) ?></li>
    <li>Samples: <?= e(implode(', ', $run->samples)) ?></li>
    <li><?= e((string) $run->runs) ?> run<?= $run->runs === 1 ? '' : 's' ?>, temperature 0, seed <?= e((string) $run->seed) ?>,
        up to <?= e((string) $run->maxAttempts) ?> attempts per translation</li>
    <?php if ($run->unloadModels !== []) : ?>
        <li>Unloaded after every request, to stay within RAM: <?= e(implode(', ', $run->unloadModels)) ?></li>
    <?php endif ?>
    <li>Started <?= e($run->startedAt?->format('Y-m-d H:i') ?? '(not recorded)') ?>
        <?php if ($run->gitCommit !== null) : ?> · commit <code><?= e(substr($run->gitCommit, 0, 10)) ?></code><?php endif ?>
        · loaded <?= e($run->importedAt->format('Y-m-d H:i')) ?></li>
</ul>
<?php if (!$run->finished()) : ?>
    <p class="notice" role="note"><span class="badge badge-warn"><?= icon('clock') ?> unfinished</span>
        <?= e((string) $run->done) ?> of <?= e((string) $run->expected) ?> translations ran. A model with fewer runs
        than the others is compared on what it finished.</p>
<?php endif ?>
<p class="hint">Expression mode asks the model only for COMPUTE expressions and conditions that rules cannot write;
    a sample with none (04-stock) passes without a model call, for every model.</p>
</section>

<section class="card">
    <h2>Score per model and mode</h2>
    <p class="hint">0 to 100, the mean over every sample, target and run: code runs 20 %, tests pass 50 %,
        few repairs 15 %, explanation passes the rule checks 15 %. Only “passed” means every case printed what
        COBOL printed.</p>
    <figure class="chart" id="score-chart" aria-describedby="score-table">
        <noscript><p class="muted">The chart needs JavaScript; the table below has the same numbers.</p></noscript>
    </figure>
    <?php if ($report->groups === []) : ?>
        <p class="muted">No scores loaded.</p>
    <?php else : ?>
        <div class="scroll">
        <table class="table" id="score-table">
            <thead>
            <tr><th>Model</th><th>Mode</th><th class="num">Score</th><th class="num">Passed</th><th>Per run</th>
                <th>Same every run</th><th class="num">Explanation ok</th><th class="num">Output tokens</th>
                <th class="num">Seconds</th></tr>
            </thead>
            <tbody>
            <?php foreach ($report->groups as $group) : ?>
                <tr>
                    <td><?= e($group['model']) ?></td>
                    <td><?= e($group['mode']) ?></td>
                    <td class="num"><strong><?= e($group['mean_score']) ?></strong></td>
                    <td class="num"><?= e((string) $group['passed']) ?>/<?= e((string) $group['cells']) ?></td>
                    <td><?= e($perRun($group)) ?></td>
                    <td><?= $group['stable'] ? 'yes' : 'no' ?></td>
                    <td class="num"><?= e((string) $group['explanation_percent']) ?> %</td>
                    <td class="num"><?= e((string) $group['mean_output_tokens']) ?></td>
                    <td class="num"><?= e((string) $group['mean_seconds']) ?></td>
                </tr>
            <?php endforeach ?>
            </tbody>
        </table>
        </div>
        <p class="hint">Output tokens and seconds are means per translation (seconds include the sandbox runs).</p>
    <?php endif ?>
</section>

<?php if ($report->groups !== []) : ?>
<section class="card">
    <h2>Runs passed per sample and target</h2>
    <p class="hint">Each cell: the runs in which every test case passed, of the runs done. Brighter is more.</p>
    <ul class="legend" aria-label="Legend">
        <li><span class="swatch level-0"></span>none</li>
        <li><span class="swatch level-1"></span>under half</li>
        <li><span class="swatch level-2"></span>half or more</li>
        <li><span class="swatch level-3"></span>all</li>
    </ul>
    <div class="scroll">
    <table class="heatmap" id="pass-grid">
        <thead>
        <tr>
            <th rowspan="2" scope="col">Model</th><th rowspan="2" scope="col">Mode</th>
            <?php foreach ($run->samples as $sample) : ?>
                <th colspan="<?= e((string) count($run->targets)) ?>" scope="colgroup"><?= e($sample) ?></th>
            <?php endforeach ?>
        </tr>
        <tr>
            <?php foreach ($run->samples as $sample) : ?>
                <?php foreach ($run->targets as $target) : ?>
                    <th scope="col" class="target"><?= e($targetNames[$target] ?? $target) ?></th>
                <?php endforeach ?>
            <?php endforeach ?>
        </tr>
        </thead>
        <tbody>
        <?php foreach ($report->groups as $group) : ?>
            <tr>
                <th scope="row"><?= e($group['model']) ?></th>
                <th scope="row" class="mode"><?= e($group['mode']) ?></th>
                <?php foreach ($run->samples as $sample) : ?>
                    <?php foreach ($run->targets as $target) : ?>
                        <?php $pair = $cells[$group['model'] . "\0" . $group['mode']][$sample . "\0" . $target] ?? null ?>
                        <?php if ($pair === null) : ?>
                            <td class="cell empty" data-tip="<?= e("{$group['model']} · {$group['mode']} · {$sample} · " . ($targetNames[$target] ?? $target) . ': not run') ?>">–</td>
                        <?php else : ?>
                            <td class="cell level-<?= e((string) $level($pair['passed'], $pair['done'])) ?>"
                                data-tip="<?= e("{$group['model']} · {$group['mode']} · {$sample} · " . ($targetNames[$target] ?? $target)
                                    . ": passed in {$pair['passed']} of {$pair['done']} run" . ($pair['done'] === 1 ? '' : 's')) ?>"><?= e("{$pair['passed']}/{$pair['done']}") ?></td>
                        <?php endif ?>
                    <?php endforeach ?>
                <?php endforeach ?>
            </tr>
        <?php endforeach ?>
        </tbody>
    </table>
    </div>
</section>
<?php endif ?>
<div class="tooltip" id="chart-tip" role="tooltip" hidden></div>
</div>
