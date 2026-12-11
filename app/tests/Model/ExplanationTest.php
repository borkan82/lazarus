<?php

declare(strict_types=1);

namespace App\Tests\Model;

use App\Model\Explanation;
use DateTimeImmutable;
use PHPUnit\Framework\TestCase;

final class ExplanationTest extends TestCase
{
    public function testParagraphsFollowTheSourceOrder(): void
    {
        $source = <<<'COBOL'
                   PROCEDURE DIVISION.
                   MAIN-PARA.
                       PERFORM READ-INPUT
                       PERFORM PRINT-TOTAL
                       STOP RUN.
                   READ-INPUT.
                       ACCEPT WS-X.
                   PRINT-TOTAL.
                       DISPLAY WS-X.
            COBOL;
        // jsonb gives keys back shortest first.
        $explanation = new Explanation(1, 'm', 1, 'passed_checks', 's', [
            'GONE' => 'not in the source',
            'MAIN-PARA' => 'a',
            'READ-INPUT' => 'b',
            'PRINT-TOTAL' => 'c',
        ], [], new DateTimeImmutable());

        self::assertSame(
            ['MAIN-PARA', 'READ-INPUT', 'PRINT-TOTAL', 'GONE'],
            array_keys($explanation->paragraphsInOrder($source)),
            'a PERFORM of a paragraph is not its header',
        );
    }
}
