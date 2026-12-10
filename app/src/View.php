<?php

declare(strict_types=1);

namespace App;

use InvalidArgumentException;
use Throwable;

/**
 * Plain PHP templates in templates/. A template prints every value through
 * e(); the layout gets the rendered page as $content.
 */
final readonly class View
{
    public function __construct(private string $templateDir)
    {
    }

    /** @param array<string, mixed> $vars */
    public function render(string $template, array $vars = [], ?string $layout = 'layout'): string
    {
        $content = $this->renderFile($template, $vars);
        if ($layout === null) {
            return $content;
        }

        return $this->renderFile($layout, ['content' => $content] + $vars);
    }

    /** @param array<string, mixed> $vars */
    private function renderFile(string $template, array $vars): string
    {
        $file = $this->templateDir . '/' . $template . '.php';
        if (!preg_match('#^[a-z0-9_-]+(/[a-z0-9_-]+)*$#', $template) || !is_file($file)) {
            throw new InvalidArgumentException("Unknown template: {$template}");
        }

        return (static function (string $__file, array $__vars): string {
            extract($__vars, EXTR_SKIP);
            ob_start();
            try {
                require $__file;
            } catch (Throwable $error) {
                ob_end_clean();
                throw $error;
            }

            return (string) ob_get_clean();
        })($file, $vars);
    }
}
