<?php

declare(strict_types=1);

/**
 * @var list<App\Model\BenchmarkRun> $runs
 */
?>
<div class="page-head">
    <div>
        <h1>Benchmarks</h1>
        <p class="meta"><span>Local models translating the five samples, each translation proven by the equivalence tests</span></p>
    </div>
</div>

<section class="card" aria-label="Benchmark runs">
    <p class="hint">A benchmark runs on the host (<code>make bench</code>) and is loaded here by <code>make bench-import</code>;
        the method is in <code>docs/benchmark-method.md</code>.</p>
    <?php if ($runs === []) : ?>
        <div class="empty-state">
            <?= icon('chart') ?>
            <p class="empty-title">No benchmark loaded yet.</p>
            <p class="muted">Run <code>make bench</code>, then <code>make bench-import BENCH_ID=…</code>.</p>
        </div>
    <?php else : ?>
        <div class="scroll">
        <table class="table">
            <thead>
            <tr><th>Benchmark</th><th>Started</th><th>Models</th><th>Modes</th><th class="num">Runs</th><th>Translations</th></tr>
            </thead>
            <tbody>
            <?php foreach ($runs as $run) : ?>
                <tr>
                    <td><span class="file-name"><?= icon('chart') ?><a href="/benchmarks/<?= e((string) $run->id) ?>"><?= e($run->key) ?></a></span></td>
                    <td class="nowrap"><?= e($run->startedAt?->format('Y-m-d H:i') ?? '–') ?></td>
                    <td><?= e(implode(', ', $run->models)) ?></td>
                    <td><?= e(implode(', ', $run->modes)) ?></td>
                    <td class="num"><?= e((string) $run->runs) ?></td>
                    <td class="nowrap">
                        <?= e((string) $run->done) ?> of <?= e((string) $run->expected) ?>
                        <?php if (!$run->finished()) : ?>
                            <span class="badge badge-warn"><?= icon('clock') ?> unfinished</span>
                        <?php endif ?>
                    </td>
                </tr>
            <?php endforeach ?>
            </tbody>
        </table>
        </div>
    <?php endif ?>
</section>
