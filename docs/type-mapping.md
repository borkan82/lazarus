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

## Unsupported for now

These fail with `UnsupportedConstructError` ("unsupported construct: …"):

- `USAGE` other than `DISPLAY`: `COMP`, `COMP-1` to `COMP-6`, `BINARY`, `PACKED-DECIMAL`, `INDEX`, `POINTER`, `NATIONAL`
- `PICTURE` symbol `P` (decimal scaling)
- Edited pictures with `CR`, `DB`, `*`, `B`, `0` or `/`, floating insertion (`$$$9`, `---9`), or `Z` after `9`
- `REDEFINES`, `RENAMES` (level 66), `OCCURS ... DEPENDING ON / INDEXED BY / KEY`
- `JUSTIFIED`, `BLANK WHEN ZERO`, `SYNCHRONIZED`, `EXTERNAL`, `GLOBAL`, `BASED`
- Continuation lines (`-` in column 7)
- Reserved words in the program: `COPY`, `REPLACE`, `EXEC`, file I/O (`SELECT`, `FD`, `OPEN`, `READ`, `WRITE`, …), `SORT`/`MERGE`, `GO TO`, `ALTER`, `CALL`, `CANCEL`, `ENTRY`, report writer

## PHP target

Comes with Phase 2: numerics as `bcmath` strings, with the same rules.
