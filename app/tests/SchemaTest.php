<?php

declare(strict_types=1);

namespace App\Tests;

use App\Database;
use App\Migrator;
use PDOException;

final class SchemaTest extends DatabaseTestCase
{
    public function testMigrationsApplyOnceThenNothingIsPending(): void
    {
        self::assertContains('001_init.sql', $this->applied);
        self::assertSame([], (new Migrator($this->pdo, dirname(__DIR__) . '/migrations'))->migrate());
    }

    public function testATranslateJobNeedsATargetAndAnExplainJobHasNone(): void
    {
        $program = $this->program();
        $insert = $this->pdo->prepare('INSERT INTO job (program_id, kind, target) VALUES (:p, :k, :t)');
        $insert->execute(['p' => $program, 'k' => 'translate', 't' => 'php']);
        $insert->execute(['p' => $program, 'k' => 'explain', 't' => null]);

        $this->expectException(PDOException::class);
        $insert->execute(['p' => $program, 'k' => 'translate', 't' => null]);
    }

    public function testTestCaseInputKeepsEveryByte(): void
    {
        $program = $this->program();
        $bytes = "A\x00\xff\r\n";
        $insert = $this->pdo->prepare(
            'INSERT INTO test_case (program_id, name, input) VALUES (:p, :n, :i) RETURNING id'
        );
        $insert->bindValue('p', $program);
        $insert->bindValue('n', '01-basic');
        $insert->bindValue('i', $bytes, \PDO::PARAM_LOB);
        $insert->execute();
        $id = $insert->fetchColumn();

        $select = $this->pdo->prepare('SELECT input FROM test_case WHERE id = :id');
        $select->execute(['id' => $id]);
        $stored = $select->fetchColumn();
        self::assertSame($bytes, Database::bytes($stored));
    }

    public function testACopybookNameIsACobolWordAndUniqueInItsProjectInAnyCase(): void
    {
        $this->program();
        $insert = $this->pdo->prepare(
            'INSERT INTO copybook (project_id, name, source, source_sha256)'
            . " SELECT id, :name, '', repeat('0', 64) FROM project"
        );
        $insert->execute(['name' => 'CUST-REC']);
        foreach (['cust-rec', '-REC', 'REC-', 'A B', str_repeat('A', 32)] as $name) {
            try {
                $insert->execute(['name' => $name]);
                self::fail("accepted {$name}");
            } catch (PDOException $error) {
                self::assertContains($error->getCode(), ['23505', '23514'], $name);
            }
        }
    }

    private function program(): int
    {
        $this->pdo->exec("INSERT INTO project (name) VALUES ('p')");
        $statement = $this->pdo->prepare(
            'INSERT INTO program (project_id, name, source, source_sha256, loc)'
            . " SELECT id, 'PAYROLL', '', repeat('0', 64), 0 FROM project RETURNING id"
        );
        $statement->execute();

        return (int) $statement->fetchColumn();
    }
}
