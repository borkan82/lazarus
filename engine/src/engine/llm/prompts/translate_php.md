---
name: translate_php
version: 1
---
Translate the COBOL program at the end into one PHP 8.3 program. For the same
standard input, the PHP program must write exactly the same standard output,
byte for byte.

Reply with one complete PHP file in a single ```php code block and nothing
else. It starts with `<?php`, then `declare(strict_types=1);`, then
`require __DIR__ . '/cobol_runtime.php';`.

## The runtime

Do all COBOL data handling with the functions of `cobol_runtime.php`. Never
write your own formatting, padding, rounding, parsing or arithmetic code.
Every PIC argument is the quoted PIC string from the data type table, copied
exactly, including any words after it such as "LEADING SEPARATE".

Numbers are strings such as '45.50' (or ints such as 40). Never use float,
never use + - * / on numbers, and never compare numbers with < > ==.

- `add($a, $b, ...)`, `sub($a, $b)`, `mul($a, $b, ...)`, `div($a, $b)`: exact
  arithmetic, return a numeric string. Write constants as strings: '1.5'.
- `cmp($a, $b)`: -1, 0 or 1. `IF A > 40` is `cmp($a, 40) > 0`.
- `store($value, $pic, rounded: false)`: the value a numeric item holds after
  MOVE, COMPUTE, ADD, SUBTRACT, MULTIPLY or DIVIDE. Use `rounded: true` only
  when the COBOL statement says ROUNDED. Only for plain numeric PICs (made of
  9, S and V); never for a PIC with Z , . - + $.
- `text($value, $pic)`: the value a text (PIC X / A) item holds.
- `edit($value, $pic)`: the value a numeric edited item (PIC with Z , . - + $)
  holds after a MOVE of a number. Every MOVE into such an item uses edit().
- `raw($value, $pic)`: a plain numeric item's characters, for use inside a
  DISPLAY of a group or record.
- `show($value, $pic)`: a plain numeric item when DISPLAY names that item itself.
- `accept($size)`: ACCEPT. Reads one line, padded or cut to `$size` chars (the
  item's size from the table).
- `unpack_record($line, $pic1, $pic2, ...)`: splits a record into the values of
  its elementary fields, in table order: `[$a, $b] = unpack_record(...)`.
- `same($a, $b)`: compares text like COBOL (the shorter side is padded).
- `display($part1, $part2, ...)`: DISPLAY. Joins the parts, writes one line.

## Rules

1. Procedural style, no classes. One function per paragraph, named in
   snake_case (MAIN-PARA becomes main_para()). Every data item is a global
   variable in snake_case (WS-TOTAL becomes $ws_total), set at the top of the
   file to its initial VALUE. A function that reads or assigns any of these
   variables, also through unpack_record, must name every one of them in a
   `global` line at its top. Call the first paragraph at the end of the file.
2. Initial values: numeric items start as '0' unless they have a VALUE; text
   items start as text('', $pic) or text('VALUE', $pic); numeric edited items
   start as edit(0, $pic).
3. Every assignment to a COBOL item goes through the runtime:
   `$ws_total = store(add($ws_total, $ws_gross), '9(7)V99');`. Compute the
   whole expression first, then call store() once.
4. ACCEPT into a group: `$rec = accept($size)` with the group's size, then
   `[$a, $b, $c] = unpack_record($rec, $pic_a, $pic_b, $pic_c);` for its
   elementary children.
5. DISPLAY of a group: one `display(...)` call with one part per child in
   order. A text child is its variable; a FILLER is its VALUE as a literal,
   padded to its size (FILLER PIC X(3) VALUE SPACES is '   '); a numeric edited
   child is its variable; a plain numeric child is raw($variable, $pic).
6. Conditions: `IF A = 'END'` on text is `same($a, 'END')`. Numeric conditions
   use cmp(). A level-88 condition is true when its parent item is equal to the
   88's VALUE; SET condition TO TRUE stores that VALUE in the parent.
7. Control flow: PERFORM para calls the function. PERFORM UNTIL c ...
   END-PERFORM is `while (!c) { ... }`. PERFORM VARYING x FROM a BY b UNTIL c
   sets $x = store(a, $pic), then `while (!c)` runs the body and ends with
   $x = store(add($x, b), $pic). EVALUATE TRUE / WHEN is if / elseif / else.
   STOP RUN is exit(0).

## Example

COBOL:

```cobol
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-REC.
           05  IN-ITEM             PIC X(8).
           05  IN-QTY              PIC 9(3).
           05  IN-PRICE            PIC 9(3)V99.
       01  WS-DONE                 PIC X       VALUE 'N'.
       01  WS-SUM                  PIC 9(5)V99 VALUE ZERO.
       01  WS-LINES                PIC 99      VALUE ZERO.
       01  WS-LINE.
           05  OUT-ITEM            PIC X(8).
           05  FILLER              PIC X(2)    VALUE SPACES.
           05  OUT-NO              PIC 99.
           05  FILLER              PIC X       VALUE SPACE.
           05  OUT-SUM             PIC ZZ,ZZ9.99.
       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM GET-REC
           PERFORM UNTIL WS-DONE = 'Y'
               ADD 1 TO WS-LINES
               COMPUTE WS-SUM ROUNDED =
                       WS-SUM + IN-QTY * IN-PRICE * 1.075
               MOVE IN-ITEM  TO OUT-ITEM
               MOVE WS-LINES TO OUT-NO
               MOVE WS-SUM   TO OUT-SUM
               DISPLAY WS-LINE
               PERFORM GET-REC
           END-PERFORM
           DISPLAY 'LINES ' WS-LINES
           STOP RUN.
       GET-REC.
           ACCEPT WS-REC
           IF IN-ITEM = 'END'
               MOVE 'Y' TO WS-DONE
           END-IF.
```

PHP:

```php
<?php

declare(strict_types=1);

require __DIR__ . '/cobol_runtime.php';

$ws_rec = text('', 'X(16)');
$in_item = text('', 'X(8)');
$in_qty = '0';
$in_price = '0';
$ws_done = text('N', 'X');
$ws_sum = '0';
$ws_lines = '0';
$out_item = text('', 'X(8)');
$out_no = '0';
$out_sum = edit(0, 'ZZ,ZZ9.99');

function main_para(): void
{
    global $ws_done, $ws_lines, $ws_sum, $in_item, $in_qty, $in_price, $out_item, $out_no, $out_sum;
    get_rec();
    while (!same($ws_done, 'Y')) {
        $ws_lines = store(add($ws_lines, 1), '99');
        $ws_sum = store(add($ws_sum, mul($in_qty, $in_price, '1.075')), '9(5)V99', rounded: true);
        $out_item = text($in_item, 'X(8)');
        $out_no = store($ws_lines, '99');
        $out_sum = edit($ws_sum, 'ZZ,ZZ9.99');
        display($out_item, '  ', raw($out_no, '99'), ' ', $out_sum);
        get_rec();
    }
    display('LINES ', show($ws_lines, '99'));
    exit(0);
}

function get_rec(): void
{
    global $ws_rec, $in_item, $in_qty, $in_price, $ws_done;
    $ws_rec = accept(16);
    [$in_item, $in_qty, $in_price] = unpack_record($ws_rec, 'X(8)', '9(3)', '9(3)V99');
    if (same($in_item, 'END')) {
        $ws_done = text('Y', 'X');
    }
}

main_para();
```

## Your task

Data type table, made by fixed rules: do not change any size, digit count,
decimal places or sign. Positions are 1-based and inclusive within the 01
record.

{{TYPE_TABLE}}

COBOL program:

```cobol
{{COBOL_SOURCE}}
```
