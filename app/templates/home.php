<?php

declare(strict_types=1);

/**
 * @var list<App\Model\Project> $projects
 * @var string $csrf
 * @var string|null $error
 * @var string $name
 */
?>
<h1>Projects</h1>

<?php if ($projects === []) : ?>
    <p class="muted">No projects yet.</p>
<?php else : ?>
    <ul class="list">
        <?php foreach ($projects as $project) : ?>
            <li><a href="/projects/<?= e((string) $project->id) ?>"><?= e($project->name) ?></a> <span class="muted">created <?= e($project->createdAt->format('Y-m-d')) ?></span></li>
        <?php endforeach ?>
    </ul>
<?php endif ?>

<form class="card" method="post" action="/projects">
    <input type="hidden" name="_csrf" value="<?= e($csrf) ?>">
    <label for="name">New project</label>
    <input id="name" name="name" maxlength="100" required value="<?= e($name) ?>">
    <?php if ($error !== null) : ?>
        <p class="error" role="alert"><?= e($error) ?></p>
    <?php endif ?>
    <button type="submit">Create</button>
</form>
