<?php

declare(strict_types=1);

/**
 * @var string $title
 * @var string $content the rendered page, already escaped
 * @var list<string>|null $scripts paths under /assets/js
 * @var bool|null $wide
 */
?>
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title><?= e($title) ?> · COBOL modernizer</title>
    <link rel="stylesheet" href="/assets/css/app.css">
    <?php foreach ($scripts ?? [] as $script) : ?>
        <script src="/assets/js/<?= e($script) ?>" defer></script>
    <?php endforeach ?>
</head>
<body>
<header class="top">
    <a class="brand" href="/">COBOL modernizer</a>
    <nav class="nav"><a href="/">Projects</a> <a href="/benchmarks">Benchmarks</a></nav>
</header>
<main<?= ($wide ?? false) ? ' class="wide"' : '' ?>>
<?= $content ?>
</main>
</body>
</html>
