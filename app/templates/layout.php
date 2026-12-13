<?php

declare(strict_types=1);

/**
 * @var string $title
 * @var string $content the rendered page, already escaped
 * @var list<string>|null $scripts paths under /assets/js
 * @var bool|null $wide
 * @var string|null $section the nav item to mark current: projects (default) or benchmarks
 */
$current = $section ?? 'projects';
$navItems = ['projects' => ['/', 'Projects'], 'benchmarks' => ['/benchmarks', 'Benchmarks']];
?>
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="color-scheme" content="dark">
    <title><?= e($title) ?> · Lazarus</title>
    <link rel="icon" type="image/png" href="/assets/img/favicon.png">
    <link rel="stylesheet" href="/assets/css/app.css">
    <script src="/assets/js/status.js" defer></script>
    <?php foreach ($scripts ?? [] as $script) : ?>
        <script src="/assets/js/<?= e($script) ?>" defer></script>
    <?php endforeach ?>
</head>
<body>
<header class="top">
    <div class="shell top-inner<?= ($wide ?? false) ? ' wide' : '' ?>">
        <a class="brand" href="/">
            <img src="/assets/img/lazarus-mark.png" width="36" height="36" alt="">
            <span class="brand-text"><span class="brand-name">Lazarus</span><span class="brand-sub">COBOL Modernizer</span></span>
        </a>
        <nav class="nav" aria-label="Main">
            <?php foreach ($navItems as $key => [$href, $label]) : ?>
                <a href="<?= e($href) ?>"<?= $key === $current ? ' aria-current="page"' : '' ?>><?= e($label) ?></a>
            <?php endforeach ?>
        </nav>
        <span class="top-status">
            <span class="pill pill-ollama" id="ollama-status" data-state="checking" role="status" hidden>
                <span class="dot" aria-hidden="true"></span><span data-field="text">Ollama: checking…</span>
            </span>
            <span class="pill pill-quiet top-note" title="Runs on this machine; no source code leaves it"><?= icon('server') ?> Localhost · self-hosted</span>
        </span>
    </div>
</header>
<main class="shell<?= ($wide ?? false) ? ' wide' : '' ?>">
<?= $content ?>
</main>
</body>
</html>
