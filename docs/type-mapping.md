# COBOL type mapping

The rules in `engine/src/engine/cobol/datatypes.py` decide the type of every
elementary item. The LLM gets the result as a fixed table and is told not to
change it. This file is the reference for those rules. Keep it in step with
the code.

## Python target (Phase 1)

| COBOL | Example | Python | Notes |
|---|---|---|---|
| Alphanumeric `X` | `PIC X(20)` | `str`, fixed length | Padded on the right with spaces, cut off on the right |
| Alphabetic `A` | `PIC A(5)` | `str`, fixed length | As above |
| Mixed `X`/`A`/`9` | `PIC XX99` | `str`, fixed length | Treated as alphanumeric |
| Unsigned numeric | `PIC 9(3)V99` | `decimal.Decimal` | Stores the absolute value; 3 integer digits, 2 decimal places |
| Unsigned integer | `PIC 9(4)` | `decimal.Decimal` | Integers are `Decimal` too, so int and Decimal are never mixed |
| Signed numeric | `PIC S9(7)V99` | `decimal.Decimal` | Default sign: overpunched in the last digit |
| `SIGN LEADING SEPARATE` | `PIC S9(3) SIGN LEADING SEPARATE` | `decimal.Decimal` | One more byte: `+` or `-` comes first |
| `SIGN TRAILING SEPARATE` | | `decimal.Decimal` | One more byte: `+` or `-` comes last |
| Numeric edited | `PIC ZZZ,ZZ9.99`, `-ZZ9`, `$Z,ZZ9.99` | `str`, fixed length | Made by formatting a `Decimal` with the mask |
| Group item | `01 WS-REC.` | its children | Displayed as the children's text joined at their exact sizes |
| Level 88 | `88 END-OF-INPUT VALUE 'Y'.` | condition | True when the parent equals the value |
| `OCCURS n` | `05 ROW OCCURS 3.` | `list` of n | Fixed size only |
| `REDEFINES` | `05 SALE-BODY REDEFINES TRAN-BODY.` | its own type | The same characters as the item it redefines, read another way |
| `COMP-3` (`PACKED-DECIMAL`) | `PIC S9(7)V99 COMP-3` | `decimal.Decimal` | Values only: the same rules as the plain PIC; takes digits ÷ 2 + 1 bytes in its record |

Never `float`, for money or anything else.

### Storing into a numeric item

| Situation | Rule | Python |
|---|---|---|
| Extra decimal places, no `ROUNDED` | Cut toward zero | `quantize(..., rounding=ROUND_DOWN)` |
| Extra decimal places, `ROUNDED` | Half away from zero (COBOL's default `ROUNDED` mode) | `quantize(..., rounding=ROUND_HALF_UP)` |
| Too many integer digits | Keep the low-order digits | value modulo 10ⁿ |
| Negative value into an unsigned item | Keep the absolute value | `abs(...)` |

`ROUND_HALF_EVEN` (banker's rounding) and `float` both give wrong results.
Sample `01-payroll` has a case that catches this: 416.245 must become 416.25.

### Runtime helpers

`engine/src/engine/runtime/cobol_runtime.py` implements these rules for the
translated programs: `store`, `text`, `edit`, `raw`, `show`, `accept`,
`unpack`, `same` and `display`. It uses the standard library only.
`poc.py` copies it next to every translation in `.work/<sample>/`, and each
translation record stores its SHA-256. Its edge cases were measured
against GnuCOBOL 3.1.2 (see `engine/tests/test_cobol_runtime.py`):

- `DISPLAY` of a numeric item on its own shows the decimal point and a sign: `001.50`, `-001.50`. Use `show()`.
- Inside a group the item's stored characters are shown, with an overpunched sign: `0015p` = -1.50. Use `raw()`.
- `ACCEPT` at end of input gives spaces.
- A numeric field that holds non-digits (e.g. `END`) is kept as `InvalidNumeric`. It raises only when used, never giving a garbage value.

## Rule-generated skeleton (paragraph mode)

In paragraph mode the type table becomes code by rules
(`engine/src/engine/translate/skeleton*.py`), the same for Python and PHP:

| COBOL | Generated |
|---|---|
| Elementary item `WS-NET` | variable `ws_net` with its initial VALUE, and `set_ws_net(value, rounded=…)`, which stores through `store()`, `text()` or `edit()` with the item's PIC |
| Numeric item | also `show_ws_net()` for a DISPLAY of the item on its own |
| Group `WS-IN-REC` | `ws_in_rec()` returns its characters; `set_ws_in_rec(text)` for MOVE into it; `accept_ws_in_rec()` when the program ACCEPTs it |
| Level 88 `END-OF-INPUT` | `end_of_input()` and `set_end_of_input()` |
| Paragraph | a function with every data item in its `global` list; `run()` calls the paragraphs in source order, as COBOL falls through, until `stop_run()` |

Each top-level record keeps its characters in one variable (`_ws_in_rec`), just
as COBOL stores them. A field setter writes the field's characters into the
record at the field's offset; MOVE into a group writes its characters and
splits them into the fields. So a record that held `END` followed by spaces
still compares equal to `'END'`, although its numeric fields read the spaces as
zero.

`REDEFINES` uses the same record characters. A redefining item gets the
record and offset of the item it redefines; a level-01 REDEFINES uses that
item's record, and an elementary level-01 item that is redefined gets a record
of its own. The first characters come from the first definition only, which is
why a redefining item may not have a `VALUE`; the variables of a redefining
item are first read from those characters. Every setter, and MOVE into a group,
then reads again each other field whose characters it overwrote, so
`set_ws_dd(1)` also changes `ws_date` when `WS-DATE-PARTS REDEFINES WS-DATE`.
A numeric field that the other layout filled with non-digits reads as
`InvalidNumeric`, which raises only when it is used. Programs without
`REDEFINES` get exactly the code they got before.

`COMP-3` is kept by value only. Storing, truncating, `ROUNDED` and DISPLAY of
the field on its own follow the plain PIC (GnuCOBOL shows a packed
`S9(5)V99` as `+00012.50`, the same as a DISPLAY numeric with that PIC). Its
packed bytes are never modelled: the field gets no record characters to patch,
its place in the record (digits ÷ 2 + 1 bytes, so the fields after it keep their
COBOL offsets) is spaces, and a group that holds it gets no getter, setter or
ACCEPT helper. So the rules refuse, as "unsupported construct", any use of such
a group in the PROCEDURE DIVISION (DISPLAY, MOVE, ACCEPT or a comparison would
show or copy packed bytes) and a `REDEFINES` over or of a `COMP-3` item. A
subgroup without `COMP-3` inside such a group (`WS-OUT` in sample `08-loans`)
is used as usual.

The skeleton also rejects, as "unsupported construct": `OCCURS`, VALUE on a
group, `VALUE ALL` / `HIGH-VALUES` / `LOW-VALUES` / `QUOTE`, level 88 with more
than one value or `THRU`, ACCEPT into a numeric item, `ACCEPT ... FROM`, and
names that would collide with each other, the runtime, or (PHP) a built-in
function.

## Unsupported for now

These fail with `UnsupportedConstructError` ("unsupported construct: …"):

- `USAGE` other than `DISPLAY` and `COMP-3`: `COMP`, `COMP-1`, `COMP-2`, `COMP-4` to `COMP-6`, `BINARY`, `INDEX`, `POINTER`, `NATIONAL`
- `COMP-3` on a non-numeric PIC or with a `SIGN` clause; a group holding `COMP-3` used as a whole; `REDEFINES` over `COMP-3`
- `PICTURE` symbol `P` (decimal scaling)
- Edited pictures with `CR`, `DB`, `*`, `B`, `0` or `/`, floating insertion (`$$$9`, `---9`), or `Z` after `9`
- `REDEFINES` larger than the item it redefines, with a `VALUE` inside it, with `OCCURS`, or as a FILLER at level 01
- `RENAMES` (level 66), `OCCURS ... DEPENDING ON / INDEXED BY / KEY`
- `JUSTIFIED`, `BLANK WHEN ZERO`, `SYNCHRONIZED`, `EXTERNAL`, `GLOBAL`, `BASED`
- Continuation lines (`-` in column 7)
- `COPY` in any form but `COPY name.` alone on its line: `COPY ... REPLACING`, `COPY ... OF` / `IN` a library, a literal name, COPY among other code (see "Copybooks" in `docs/architecture.md`)
- Reserved words in the program: `REPLACE`, `EXEC`, file I/O (`SELECT`, `FD`, `OPEN`, `READ`, `WRITE`, …), `SORT`/`MERGE`, `GO TO`, `ALTER`, `CALL`, `CANCEL`, `ENTRY`, report writer

## PHP target (Phase 2)

The same type table and the same storing rules as the Python target. Only the
representation differs:

| COBOL | PHP |
|---|---|
| Numeric (signed or not, with or without `V`, `COMP-3` too) | `bcmath` numeric string, e.g. `"-1.50"` |
| Alphanumeric, alphabetic, numeric edited | `string`, fixed length |
| Group | its children |
| `OCCURS n` | `array` of n |

`float` is rejected: every runtime helper throws a `TypeError` when given one.

### Runtime helpers

`engine/src/engine/runtime/cobol_runtime.php` (PHP 8.3, `declare(strict_types=1)`,
needs `bcmath`) has the same helpers as the Python runtime: `store`, `text`,
`edit`, `raw`, `show`, `accept`, `same`, `display`, plus:

- `unpack_record` in place of `unpack`, which is a PHP built-in
- `add(...)`, `sub`, `mul(...)`, `div` and `cmp` for arithmetic and comparison,
  because PHP's `+`, `*` and `<` would turn numeric strings into floats
- `store($value, $spec, rounded: true)` for `ROUNDED`

Intermediate results keep 30 decimal places (`COBOL_SCALE`) before `store`
applies the item's own scale. Every PHP warning is turned into an exception, so
a translation cannot pass while it ignores one.

Both runtimes are checked against the same vectors,
`engine/tests/runtime_vectors.json`: `test_cobol_runtime.py` runs them in
Python, and `test_runtime_php.py` runs them in the `php` sandbox image through
`engine/tests/php/run_vectors.php`.
