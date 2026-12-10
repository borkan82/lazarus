<?php

/**
 * Checks cobol_runtime.php against the shared vectors in runtime_vectors.json,
 * plus PHP-only checks. Run inside the php sandbox image by
 * tests/test_runtime_php.py, with "AB\r\n" on standard input.
 *
 * Usage: php run_vectors.php <cobol_runtime.php> <runtime_vectors.json>
 * Prints one line per failure and a summary; exit code 1 when anything fails.
 */

declare(strict_types=1);

require $argv[1];

$vectors = json_decode((string) file_get_contents($argv[2]), true, flags: JSON_THROW_ON_ERROR);
$failures = [];
$checks = 0;

function check(string $label, mixed $expected, mixed $actual): void
{
    global $failures, $checks;
    $checks++;
    if ($expected !== $actual) {
        $failures[] = sprintf('%s: expected %s, got %s', $label, var_export($expected, true), var_export($actual, true));
    }
}

function throws(string $label, callable $fn, string $class, string $contains = ''): void
{
    global $failures, $checks;
    $checks++;
    try {
        $fn();
        $failures[] = "$label: expected $class, nothing was thrown";
    } catch (Throwable $e) {
        if (!$e instanceof $class || ($contains !== '' && !str_contains($e->getMessage(), $contains))) {
            $failures[] = "$label: expected $class containing '$contains', got " . $e::class . ': ' . $e->getMessage();
        }
    }
}

foreach ($vectors['store'] as [$value, $spec, $rounded, $expected]) {
    check("store('$value', '$spec', $rounded)", $expected, store($value, $spec, $rounded));
}
foreach ($vectors['edit'] as [$value, $mask, $expected]) {
    check("edit('$value', '$mask')", $expected, edit($value, $mask));
}
foreach ($vectors['raw'] as [$value, $spec, $expected]) {
    check("raw('$value', '$spec')", $expected, raw($value, $spec));
}
foreach ($vectors['show'] as [$value, $spec, $expected]) {
    check("show('$value', '$spec')", $expected, show($value, $spec));
}
foreach ($vectors['text'] as [$value, $spec, $expected]) {
    check("text('$value', " . var_export($spec, true) . ')', $expected, text($value, $spec));
}
foreach ($vectors['same'] as [$a, $b, $expected]) {
    check("same('$a', '$b')", $expected, same($a, $b));
}
foreach ($vectors['unpack'] as [$line, $specs, $expected]) {
    $values = unpack_record($line, ...$specs);
    foreach ($expected as $i => $want) {
        $label = "unpack_record('$line')[$i]";
        if (is_array($want)) {
            check("$label is InvalidNumeric", true, $values[$i] instanceof InvalidNumeric);
            check("$label field", $want['invalid'], $values[$i] instanceof InvalidNumeric ? $values[$i]->field : null);
        } else {
            check($label, $want, $values[$i]);
        }
    }
}
foreach ($vectors['bad_pic'] as $spec) {
    throws("pic('$spec')", static fn () => pic($spec), ValueError::class);
}

// --- PHP only ----------------------------------------------------------------

check('add', '3.5', rtrim(rtrim(add(1, '2.5'), '0'), '.'));
check('sub', '-0.5', rtrim(rtrim(sub('2', '2.5'), '0'), '.'));
check('mul', '1242.4375', rtrim(add(mul('40', '25.75'), mul('5.5', '25.75', '1.5')), '0'));
check('div keeps precision for store()', '0.33', store(div(1, 3), '9V99'));
check('payroll gross', '1242.44', store(add(mul('40', '25.75'), mul('5.5', '25.75', '1.5')), '9(6)V99', true));
check('cmp greater', 1, cmp('45.50', 40));
check('cmp equal', 0, cmp('40.00', 40));
check('cmp less', -1, cmp('-0.01', 0));
throws('float rejected by store()', static fn () => store(1.5, '9V9'), TypeError::class);
throws('float rejected by add()', static fn () => add(1.5), TypeError::class);
throws('non-number rejected', static fn () => add('12A'), TypeError::class, 'not a number');
throws('store() on an edited PIC', static fn () => store(1, 'ZZZ9'), ValueError::class, 'numeric PIC');
throws('edit() on a numeric PIC', static fn () => edit(1, '9(3)'), ValueError::class, 'edited PIC');
[$bad] = unpack_record('12A45', '9(5)');
throws('InvalidNumeric in add()', static fn () => add($bad, 1), ValueError::class, "invalid numeric data '12A45'");
throws('InvalidNumeric in cmp()', static fn () => cmp($bad, 40), ValueError::class, 'was used');
throws('InvalidNumeric in store()', static fn () => store($bad, '9(5)'), ValueError::class, 'was used');
throws('InvalidNumeric in edit()', static fn () => edit($bad, 'ZZ9'), ValueError::class, 'was used');
check('raw() keeps the characters of an InvalidNumeric', '12A45', raw($bad, '9(5)'));
throws('warnings become exceptions', static fn () => $undefined + 1, ErrorException::class, 'Undefined variable');
check('accept pads', 'AB   ', accept(5));
check('accept at end of input', '     ', accept(5));

ob_start();
display('A', '  ', edit(7, 'ZZ9'));
check('display', "A    7\n", ob_get_clean());

foreach ($failures as $failure) {
    echo "FAIL $failure\n";
}
printf("%d checks, %d failed\n", $checks, count($failures));
exit($failures === [] ? 0 : 1);
