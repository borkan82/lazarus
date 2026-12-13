<?php

declare(strict_types=1);

/**
 * @var list<App\Model\Project> $projects
 * @var string $csrf
 * @var string|null $error
 * @var string $name
 */
?>
<div class="page-head">
    <div>
        <h1>Projects</h1>
        <p class="meta"><span>Explain COBOL, translate it to Python and PHP, and prove every translation with equivalence tests</span></p>
    </div>
</div>

<div class="split">
    <section class="stack" aria-label="Projects">
        <?php if ($projects === []) : ?>
            <div class="card">
                <div class="empty-state">
                    <?= icon('folder') ?>
                    <p class="empty-title">No projects yet.</p>
                    <p class="muted">Create one to upload COBOL programs and their copybooks.</p>
                </div>
            </div>
        <?php else : ?>
            <ul class="tiles">
                <?php foreach ($projects as $project) : ?>
                    <li class="tile">
                        <span class="tile-icon"><?= icon('folder') ?></span>
                        <span class="tile-body">
                            <a href="/projects/<?= e((string) $project->id) ?>"><?= e($project->name) ?></a>
                            <span class="muted">Created <?= e($project->createdAt->format('M j, Y')) ?></span>
                        </span>
                    </li>
                <?php endforeach ?>
            </ul>
        <?php endif ?>
    </section>

    <aside class="stack">
        <form class="card form" method="post" action="/projects">
            <input type="hidden" name="_csrf" value="<?= e($csrf) ?>">
            <div>
                <h2>New project</h2>
                <p class="card-sub">A project holds programs and the copybooks they share</p>
            </div>
            <div class="field">
                <label for="name">Name</label>
                <input id="name" name="name" maxlength="100" required value="<?= e($name) ?>">
            </div>
            <?php if ($error !== null) : ?>
                <p class="alert" role="alert"><?= icon('alert') ?> <?= e($error) ?></p>
            <?php endif ?>
            <button class="btn btn-primary btn-block" type="submit"><?= icon('plus') ?> Create project</button>
        </form>
    </aside>
</div>
