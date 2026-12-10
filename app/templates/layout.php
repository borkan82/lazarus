<?php

declare(strict_types=1);

/**
 * @var string $title
 * @var string $content the rendered page, already escaped
 */
?>
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title><?= e($title) ?> · COBOL modernizer</title>
    <link rel="stylesheet" href="/assets/css/app.css">
</head>
<body>
<header class="top">
    <a class="brand" href="/">COBOL modernizer</a>
</header>
<main>
<?= $content ?>
</main>
</body>
</html>
