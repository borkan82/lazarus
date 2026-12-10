<?php

declare(strict_types=1);

namespace App\Tests;

use App\Migrator;
use PHPUnit\Framework\TestCase;
use RuntimeException;

final class MigratorTest extends TestCase
{
    public function testPendingIsSortedAndSkipsApplied(): void
    {
        self::assertSame(
            ['002_b.sql', '010_c.sql'],
            Migrator::pending(['010_c.sql', '001_a.sql', '002_b.sql'], ['001_a.sql']),
        );
        self::assertSame([], Migrator::pending(['001_a.sql'], ['001_a.sql']));
    }

    public function testBadFileNamesAreRefused(): void
    {
        $this->expectException(RuntimeException::class);
        Migrator::pending(['1_init.sql'], []);
    }

    public function testTheMigrationFilesAreWellNamed(): void
    {
        $files = array_map('basename', glob(dirname(__DIR__) . '/migrations/*.sql') ?: []);
        self::assertContains('001_init.sql', $files);
        self::assertSame($files, Migrator::pending($files, []));
    }
}
