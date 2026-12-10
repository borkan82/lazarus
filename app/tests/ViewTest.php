<?php

declare(strict_types=1);

namespace App\Tests;

use App\Model\Project;
use App\View;
use DateTimeImmutable;
use InvalidArgumentException;
use PHPUnit\Framework\TestCase;

final class ViewTest extends TestCase
{
    private View $view;

    protected function setUp(): void
    {
        $this->view = new View(dirname(__DIR__) . '/templates');
    }

    public function testHomeEscapesEverythingItPrints(): void
    {
        $html = $this->view->render('home', [
            'title' => '<Projects>',
            'projects' => [new Project(1, '<script>alert(1)</script>', new DateTimeImmutable('2026-12-10'))],
            'csrf' => 'tok"en',
            'error' => '<b>bad</b>',
            'name' => '"x"',
        ]);
        self::assertStringNotContainsString('<script>', $html);
        self::assertStringNotContainsString('<b>bad', $html);
        self::assertStringContainsString('&lt;script&gt;alert(1)&lt;/script&gt;', $html);
        self::assertStringContainsString('<title>&lt;Projects&gt; · COBOL modernizer</title>', $html);
        self::assertStringContainsString('value="tok&quot;en"', $html);
        self::assertStringContainsString('value="&quot;x&quot;"', $html);
    }

    public function testEmptyProjectList(): void
    {
        $html = $this->view->render('home', [
            'title' => 'Projects', 'projects' => [], 'csrf' => 't', 'error' => null, 'name' => '',
        ]);
        self::assertStringContainsString('No projects yet.', $html);
        self::assertStringNotContainsString('role="alert"', $html);
    }

    public function testOnlyPlainTemplateNamesAreAccepted(): void
    {
        $this->expectException(InvalidArgumentException::class);
        $this->view->render('../src/bootstrap');
    }
}
