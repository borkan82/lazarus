<?php

declare(strict_types=1);

/**
 * Escape a value for HTML text and attribute values. Every value a template
 * prints goes through this function.
 */
function e(string|int|float|null $value): string
{
    return htmlspecialchars((string) $value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
}

/**
 * An inline SVG icon (24 x 24, stroked in currentColor), hidden from screen
 * readers: the text next to it carries the meaning. The markup is a constant
 * of this function, never user input, so templates print it unescaped.
 */
function icon(string $name): string
{
    $paths = [
        'check' => '<path d="M20 6 9 17l-5-5"/>',
        'cross' => '<path d="M18 6 6 18M6 6l12 12"/>',
        'code' => '<path d="m16 18 6-6-6-6M8 6l-6 6 6 6"/>',
        'download' => '<path d="M12 3v12m-5-5 5 5 5-5M4 19h16"/>',
        'upload' => '<path d="M12 15V3m-5 5 5-5 5 5M4 19h16"/>',
        'file' => '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h6"/>',
        'files' => '<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h2"/>',
        'folder' => '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
        'server' => '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
        'plus' => '<path d="M12 5v14M5 12h14"/>',
        'play' => '<path d="M7 4v16l13-8z"/>',
        'chart' => '<path d="M4 20V4M4 20h16M8 16v-5M13 16V8M18 16v-3"/>',
        'clock' => '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
        'alert' => '<path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9 2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>',
    ];
    if (!isset($paths[$name])) {
        throw new InvalidArgumentException("Unknown icon: {$name}");
    }

    return '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">' . $paths[$name] . '</svg>';
}
