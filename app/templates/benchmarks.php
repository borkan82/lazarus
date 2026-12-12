<?php

declare(strict_types=1);

/**
 * @var list<App\Model\BenchmarkRun> $runs
 */
?>
<h1>Benchmarks</h1>
<p class="muted">Local models translating the five samples, each translation proven by the equivalence tests.
    A benchmark runs on the host (<code>make bench</code>) and is loaded here by <code>make bench-import</code>;
    the method is in <code>docs/benchmark-method.md</code>.</p>

<?php if ($runs === []) : ?>
    <p class="muted">No benchmark loaded yet.</p>
<?php else : ?>
    <table class="table">
        <thead>
        <tr><th>Benchmark</th><th>Started</th><th>Models</th><th>Modes</th><th>Runs</th><th>Translations</th></tr>
        </thead>
        <tbody>
        <?php foreach ($runs as $run) : ?>
            <tr>
                <td><a href="/benchmarks/<?= e((string) $run->id) ?>"><?= e($run->key) ?></a></td>
                <td><?= e($run->startedAt?->format('Y-m-d H:i') ?? '–') ?></td>
                <td><?= e(implode(', ', $run->models)) ?></td>
                <td><?= e(implode(', ', $run->modes)) ?></td>
                <td class="num"><?= e((string) $run->runs) ?></td>
                <td class="num">
                    <?= e((string) $run->done) ?> of <?= e((string) $run->expected) ?>
                    <?php if (!$run->finished()) : ?>
                        <span class="badge badge-warn">unfinished</span>
                    <?php endif ?>
                </td>
            </tr>
        <?php endforeach ?>
        </tbody>
    </table>
<?php endif ?>
