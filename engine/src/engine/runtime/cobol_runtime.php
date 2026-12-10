<?php

/**
 * COBOL runtime helpers for translated PHP programs.
 *
 * This file is copied next to every translation and runs inside the php
 * sandbox (PHP 8.3 + bcmath). It mirrors cobol_runtime.py and reproduces
 * GnuCOBOL's behaviour for USAGE DISPLAY data. Numbers are bcmath strings,
 * never float.
 *
 *   store($value, '9(3)V99', rounded: false) : string   value stored in a numeric item
 *   text($value, 'X(20)')                    : string   value stored in a text item
 *   edit($value, 'ZZZ,ZZ9.99')               : string   value moved to a numeric edited item
 *   show($value, 'S9(3)V99')                 : string   DISPLAY of a numeric item on its own
 *   raw($value, 'S9(3)V99')                  : string   the item's characters inside a record
 *   accept($size)                            : string   ACCEPT: one input line, padded or cut
 *   unpack_record($line, 'X(20)', ...)      : array    split a record into its fields
 *   same($a, $b)                             : bool     text comparison, shorter side padded
 *   display(...$parts)                       : void     DISPLAY: parts joined, one newline
 *
 * Arithmetic (int or numeric string in, bcmath string out, full precision;
 * rounding happens only in store()):
 *
 *   add(...$x)  sub($a, $b)  mul(...$x)  div($a, $b)  cmp($a, $b) : int (-1, 0, 1)
 *
 * A numeric PIC may end with "LEADING SEPARATE" or "TRAILING SEPARATE".
 * The rules match docs/type-mapping.md.
 */

declare(strict_types=1);

const COBOL_SCALE = 30; // digits after the point for intermediate results

// Every warning or notice is a bug in a translation: fail loudly.
set_error_handler(static function (int $severity, string $message, string $file, int $line): bool {
    throw new ErrorException($message, 0, $severity, $file, $line);
});

/** A numeric field whose characters are not a number. Any use fails loudly. */
final class InvalidNumeric
{
    public function __construct(public readonly string $field, public readonly string $spec)
    {
    }

    public function fail(): never
    {
        throw new ValueError(
            "invalid numeric data '{$this->field}' for PIC '{$this->spec}' was used"
        );
    }
}

/** @return array{kind: string, expanded: string, size: int, digits: int, scale: int, signed: bool, sign: string} */
function pic(string $spec): array
{
    static $cache = [];
    if (isset($cache[$spec])) {
        return $cache[$spec];
    }
    $words = preg_split('/\s+/', strtoupper(trim($spec)), -1, PREG_SPLIT_NO_EMPTY);
    if ($words === false || $words === []) {
        throw new ValueError('empty PIC');
    }
    $picture = array_shift($words);
    $clause = implode(' ', $words);
    $expanded = preg_replace_callback(
        '/(.)\((\d+)\)/',
        static fn (array $m): string => str_repeat($m[1], (int) $m[2]),
        $picture
    );
    $symbols = count_chars($expanded, 3);

    if ($symbols !== '' && trim($symbols, 'S9V') === '' && str_contains($expanded, '9')) {
        $body = str_starts_with($expanded, 'S') ? substr($expanded, 1) : $expanded;
        $parts = explode('V', $body);
        if (str_contains($body, 'S') || count($parts) > 2) {
            throw new ValueError("invalid numeric PIC '$spec'");
        }
        $signed = str_starts_with($expanded, 'S');
        if (!in_array($clause, ['', 'LEADING', 'TRAILING', 'LEADING SEPARATE', 'TRAILING SEPARATE'], true)) {
            throw new ValueError("unknown sign clause in '$spec'");
        }
        if ($clause !== '' && !$signed) {
            throw new ValueError("sign clause without S in '$spec'");
        }
        $sign = $signed ? ($clause === '' ? 'trailing' : strtolower($clause)) : '';
        $digits = strlen($parts[0]) + strlen($parts[1] ?? '');
        $size = $digits + (str_contains($sign, 'separate') ? 1 : 0);
        return $cache[$spec] = [
            'kind' => 'numeric', 'expanded' => $expanded, 'size' => $size, 'digits' => $digits,
            'scale' => strlen($parts[1] ?? ''), 'signed' => $signed, 'sign' => $sign,
        ];
    }
    if ($clause !== '') {
        throw new ValueError("sign clause on non-numeric PIC '$spec'");
    }
    if ($symbols !== '' && trim($symbols, 'XA9') === '') {
        return $cache[$spec] = [
            'kind' => 'text', 'expanded' => $expanded, 'size' => strlen($expanded),
            'digits' => 0, 'scale' => 0, 'signed' => false, 'sign' => '',
        ];
    }
    if ($symbols !== '' && trim($symbols, '9Z,.+-$') === '') {
        $point = strpos($expanded, '.');
        $fraction = $point === false ? '' : substr($expanded, $point + 1);
        return $cache[$spec] = [
            'kind' => 'edited', 'expanded' => $expanded, 'size' => strlen($expanded),
            'digits' => strlen($expanded) - strlen(str_replace(['9', 'Z'], '', $expanded)),
            'scale' => strlen($fraction) - strlen(str_replace(['9', 'Z'], '', $fraction)),
            'signed' => str_contains($expanded, '+') || str_contains($expanded, '-'),
            'sign' => '',
        ];
    }
    throw new ValueError("unsupported PIC '$spec'");
}

/** Validate and normalise a number: int or numeric string, never float. */
function num(mixed $value): string
{
    if ($value instanceof InvalidNumeric) {
        $value->fail();
    }
    if (is_float($value)) {
        throw new TypeError('float is not allowed: use a numeric string');
    }
    if (is_int($value)) {
        return (string) $value;
    }
    if (!is_string($value) || preg_match('/^[+-]?(\d+(\.\d*)?|\.\d+)$/', $value) !== 1) {
        throw new TypeError('not a number: ' . var_export($value, true));
    }
    return ltrim($value, '+');
}

function add(int|string|InvalidNumeric ...$values): string
{
    $sum = '0';
    foreach ($values as $value) {
        $sum = bcadd($sum, num($value), COBOL_SCALE);
    }
    return $sum;
}

function sub(int|string|InvalidNumeric $a, int|string|InvalidNumeric $b): string
{
    return bcsub(num($a), num($b), COBOL_SCALE);
}

function mul(int|string|InvalidNumeric ...$values): string
{
    $product = '1';
    foreach ($values as $value) {
        $product = bcmul($product, num($value), COBOL_SCALE);
    }
    return $product;
}

function div(int|string|InvalidNumeric $a, int|string|InvalidNumeric $b): string
{
    return bcdiv(num($a), num($b), COBOL_SCALE);
}

function cmp(int|string|InvalidNumeric $a, int|string|InvalidNumeric $b): int
{
    return bccomp(num($a), num($b), COBOL_SCALE);
}

/** Cut (or round half away from zero) to $scale decimals and keep the low-order digits. */
function cobol_fit(int|string|InvalidNumeric $value, int $digits, int $scale, bool $rounded): string
{
    $number = num($value);
    $negative = str_starts_with($number, '-');
    $magnitude = $negative ? substr($number, 1) : $number;
    if ($rounded) {
        $magnitude = bcadd($magnitude, '0.' . str_repeat('0', $scale) . '5', $scale + 1);
    }
    $magnitude = bcadd($magnitude, '0', $scale); // bcmath truncates toward zero
    [$integer, $fraction] = array_pad(explode('.', $magnitude), 2, '');
    $integer = ltrim(substr($integer, -max($digits - $scale, 1)), '0');
    if ($digits - $scale === 0) {
        $integer = '';
    }
    $result = ($integer === '' ? '0' : $integer) . ($scale > 0 ? '.' . $fraction : '');
    if ($negative && bccomp($result, '0', $scale) !== 0) {
        return '-' . $result;
    }
    return $result; // zero is always positive, as in COBOL
}

function store(int|string|InvalidNumeric $value, string $spec, bool $rounded = false): string
{
    $p = pic($spec);
    if ($p['kind'] !== 'numeric') {
        throw new ValueError("store() needs a numeric PIC, got '$spec'");
    }
    $result = cobol_fit($value, $p['digits'], $p['scale'], $rounded);
    return $p['signed'] ? $result : ltrim($result, '-');
}

function text(string $value, string|int $spec): string
{
    $size = is_int($spec) ? $spec : pic($spec)['size'];
    return str_pad(substr($value, 0, $size), $size);
}

/** @return array{0: string, 1: bool} zero-padded digits without a point, and the sign */
function cobol_digits(int|string|InvalidNumeric $value, int $digits, int $scale, bool $rounded = false): array
{
    $number = cobol_fit($value, $digits, $scale, $rounded);
    $negative = str_starts_with($number, '-');
    $plain = str_replace(['-', '.'], '', $number);
    return [str_pad($plain, $digits, '0', STR_PAD_LEFT), $negative];
}

function edit(int|string|InvalidNumeric $value, string $mask): string
{
    $p = pic($mask);
    if ($p['kind'] !== 'edited') {
        throw new ValueError("edit() needs an edited PIC, got '$mask'");
    }
    [$digits, $negative] = cobol_digits($value, $p['digits'], $p['scale']);
    if (trim($digits, '0') === '' && !str_contains($p['expanded'], '9')) {
        return str_repeat(' ', $p['size']); // an all-Z picture shows zero as spaces
    }
    $out = '';
    $position = 0;
    $started = false;
    foreach (str_split($p['expanded']) as $symbol) {
        if ($symbol === '9' || $symbol === 'Z') {
            $digit = $digits[$position++];
            if ($symbol === '9' || $digit !== '0' || $started) {
                $started = true;
                $out .= $digit;
            } else {
                $out .= ' ';
            }
        } elseif ($symbol === ',') {
            $out .= $started ? ',' : ' ';
        } elseif ($symbol === '.') {
            $started = true;
            $out .= '.';
        } elseif ($symbol === '-') {
            $out .= $negative ? '-' : ' ';
        } elseif ($symbol === '+') {
            $out .= $negative ? '-' : '+';
        } else {
            $out .= '$';
        }
    }
    return $out;
}

function cobol_overpunch(string $digit, bool $negative): string
{
    return $negative ? chr(ord($digit) + 0x40) : $digit;
}

function raw(int|string|InvalidNumeric $value, string $spec): string
{
    // An InvalidNumeric keeps the characters it was read from, as COBOL does.
    if ($value instanceof InvalidNumeric) {
        return $value->field;
    }
    $p = pic($spec);
    if ($p['kind'] === 'text') {
        return text((string) num_or_text($value), $p['size']);
    }
    if ($p['kind'] === 'edited') {
        return edit($value, $spec);
    }
    [$digits, $negative] = cobol_digits(store($value, $spec), $p['digits'], $p['scale']);
    return match ($p['sign']) {
        '' => $digits,
        'leading separate' => ($negative ? '-' : '+') . $digits,
        'trailing separate' => $digits . ($negative ? '-' : '+'),
        'trailing' => substr($digits, 0, -1) . cobol_overpunch(substr($digits, -1), $negative),
        default => cobol_overpunch($digits[0], $negative) . substr($digits, 1),
    };
}

function num_or_text(int|string|InvalidNumeric $value): string
{
    if ($value instanceof InvalidNumeric) {
        $value->fail();
    }
    return (string) $value;
}

function show(int|string|InvalidNumeric $value, string $spec): string
{
    $p = pic($spec);
    if ($p['kind'] !== 'numeric') {
        return raw($value, $spec);
    }
    [$digits, $negative] = cobol_digits(store($value, $spec), $p['digits'], $p['scale']);
    $integer = substr($digits, 0, $p['digits'] - $p['scale']);
    $body = $integer . ($p['scale'] > 0 ? '.' . substr($digits, $p['digits'] - $p['scale']) : '');
    $sign = $negative ? '-' : '+';
    return match ($p['sign']) {
        '' => $body,
        'trailing separate' => $body . $sign,
        default => $sign . $body,
    };
}

function accept(int $size): string
{
    $line = fgets(STDIN);
    return text($line === false ? '' : rtrim($line, "\r\n"), $size);
}

/** @return list<string|InvalidNumeric> */
function unpack_record(string $line, string ...$specs): array
{
    $total = 0;
    foreach ($specs as $spec) {
        $total += pic($spec)['size'];
    }
    $record = text($line, $total);
    $values = [];
    $offset = 0;
    foreach ($specs as $spec) {
        $p = pic($spec);
        $field = substr($record, $offset, $p['size']);
        $offset += $p['size'];
        $values[] = $p['kind'] === 'numeric' ? cobol_parse_numeric($field, $p, $spec) : $field;
    }
    return $values;
}

/** @param array{kind: string, expanded: string, size: int, digits: int, scale: int, signed: bool, sign: string} $p */
function cobol_parse_numeric(string $field, array $p, string $spec): string|InvalidNumeric
{
    $negative = false;
    $digits = $field;
    if ($p['sign'] === 'leading separate' || $p['sign'] === 'trailing separate') {
        $leading = $p['sign'] === 'leading separate';
        $negative = ($leading ? $field[0] : substr($field, -1)) === '-';
        $digits = $leading ? substr($field, 1) : substr($field, 0, -1);
    } elseif ($p['sign'] === 'trailing' || $p['sign'] === 'leading') {
        $index = $p['sign'] === 'trailing' ? strlen($digits) - 1 : 0;
        $code = ord($digits[$index]);
        if ($code >= ord('p') && $code <= ord('y')) {
            $negative = true;
            $digits[$index] = chr($code - 0x40);
        }
    }
    $digits = str_replace(' ', '0', $digits); // GnuCOBOL reads spaces in numeric data as zeros
    if ($digits === '' || !ctype_digit($digits)) {
        return new InvalidNumeric($field, $spec);
    }
    $number = $p['scale'] > 0
        ? substr($digits, 0, -$p['scale']) . '.' . substr($digits, -$p['scale'])
        : $digits;
    $number = cobol_fit($number, $p['digits'], $p['scale'], false);
    return $negative && bccomp($number, '0', $p['scale']) !== 0 ? '-' . $number : $number;
}

function same(string $left, string $right): bool
{
    $size = max(strlen($left), strlen($right));
    return str_pad($left, $size) === str_pad($right, $size);
}

function display(string ...$parts): void
{
    echo implode('', $parts), "\n";
}
