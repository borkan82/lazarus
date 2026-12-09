---
name: translate_python
version: 3
---
Translate the COBOL program at the end into one Python 3.12 program. For the
same standard input, the Python program must write exactly the same standard
output, byte for byte.

Reply with one complete Python program in a single ```python code block and
nothing else.

## The runtime

Do all COBOL data handling with the module `cobol_runtime`, which is already
installed. Never write your own formatting, padding, rounding or parsing code.
Every PIC argument is the quoted PIC string from the data type table, copied
exactly, including any words after it such as "LEADING SEPARATE".

- `store(value, pic, rounded=False) -> Decimal`: the value a numeric item holds
  after MOVE, COMPUTE, ADD, SUBTRACT, MULTIPLY or DIVIDE. Use rounded=True only
  when the COBOL statement says ROUNDED. Only for plain numeric PICs (made of
  9, S and V); never for a PIC with Z , . - + $.
- `text(value, pic) -> str`: the value a text (PIC X / A) item holds.
- `edit(value, pic) -> str`: the value a numeric edited item (PIC with Z , . -
  + $) holds after a MOVE of a number. Every MOVE into such an item uses edit().
- `raw(value, pic) -> str`: a plain numeric item's characters, for use inside a
  DISPLAY of a group or record.
- `show(value, pic) -> str`: a plain numeric item when DISPLAY names that item
  itself.
- `accept(size) -> str`: ACCEPT. Reads one line, padded or cut to `size` chars
  (the item's size from the table).
- `unpack(line, pic1, pic2, ...) -> list`: splits a record into the values of
  its elementary fields, in table order. Numeric fields come back as Decimal.
- `same(a, b) -> bool`: compares text like COBOL (the shorter side is padded).
- `display(part1, part2, ...)`: DISPLAY. Joins the parts, writes one line.

## Rules

1. Procedural style. One function per paragraph, named in snake_case
   (MAIN-PARA becomes main_para). Every data item is a module-level variable
   in snake_case (WS-TOTAL becomes ws_total), set at the top of the program to
   its initial VALUE. A function that assigns to any of these variables, also
   through unpack, must name every one of them in a `global` line at its top.
   Start the first paragraph from `if __name__ == "__main__":`.
2. Numbers are decimal.Decimal, never float. Write constants as strings:
   Decimal("1.5"). Integers like 40 or 100 may stay plain ints.
3. Initial values: numeric items start as Decimal(0) unless they have a VALUE;
   text items start as text("", pic) or text("VALUE", pic); numeric edited
   items start as edit(0, pic).
4. Every assignment to a COBOL item goes through the runtime:
   `ws_total = store(ws_total + ws_gross, "9(7)V99")`, not `ws_total += ws_gross`.
   Compute the whole expression first, then call store once.
5. ACCEPT into a group: `rec = accept(size)` with the group's size, then
   `a, b, c = unpack(rec, pic_a, pic_b, pic_c)` for its elementary children.
6. DISPLAY of a group: one `display(...)` call with one part per child in
   order. A text child is its variable; a FILLER is its VALUE as a literal,
   padded to its size (FILLER PIC X(3) VALUE SPACES is "   "); a numeric edited
   child is its variable; a plain numeric child is raw(variable, pic).
7. Conditions: `IF A = 'END'` on text is `same(a, "END")`. Numeric comparisons
   use Decimal directly. A level-88 condition is true when its parent item is
   equal to the 88's VALUE; SET condition TO TRUE stores that VALUE in the parent.
8. Control flow: PERFORM para calls the function. PERFORM UNTIL c ...
   END-PERFORM is `while not c:`. PERFORM VARYING x FROM a BY b UNTIL c sets
   x = store(a, pic), then `while not c:` runs the body and ends with
   x = store(x + b, pic). EVALUATE TRUE / WHEN is if / elif / else.
   STOP RUN is sys.exit(0).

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

Python:

```python
import sys
from decimal import Decimal

from cobol_runtime import accept, display, edit, raw, same, show, store, text, unpack

ws_rec = text("", "X(16)")
in_item = text("", "X(8)")
in_qty = Decimal(0)
in_price = Decimal(0)
ws_done = text("N", "X")
ws_sum = Decimal(0)
ws_lines = Decimal(0)
out_item = text("", "X(8)")
out_no = Decimal(0)
out_sum = edit(0, "ZZ,ZZ9.99")


def main_para():
    global ws_lines, ws_sum, out_item, out_no, out_sum
    get_rec()
    while not same(ws_done, "Y"):
        ws_lines = store(ws_lines + 1, "99")
        ws_sum = store(ws_sum + in_qty * in_price * Decimal("1.075"), "9(5)V99", rounded=True)
        out_item = text(in_item, "X(8)")
        out_no = store(ws_lines, "99")
        out_sum = edit(ws_sum, "ZZ,ZZ9.99")
        display(out_item, "  ", raw(out_no, "99"), " ", out_sum)
        get_rec()
    display("LINES ", show(ws_lines, "99"))
    sys.exit(0)


def get_rec():
    global ws_rec, in_item, in_qty, in_price, ws_done
    ws_rec = accept(16)
    in_item, in_qty, in_price = unpack(ws_rec, "X(8)", "9(3)", "9(3)V99")
    if same(in_item, "END"):
        ws_done = text("Y", "X")


if __name__ == "__main__":
    main_para()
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
