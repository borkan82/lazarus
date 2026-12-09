---
name: translate_python
version: 1
---
Translate the COBOL program below into one Python 3.12 program. For the same
standard input, the Python program must write exactly the same standard output,
byte for byte, as the COBOL program.

Rules:

1. Reply with one complete Python program in a single ```python code block and
   nothing else.
2. Use only the Python standard library.
3. Procedural style. Write one function per COBOL paragraph, named after the
   paragraph in snake_case (MAIN-PARA becomes main_para). Every data item is a
   module-level variable named after the item in snake_case (WS-TOTAL becomes
   ws_total). Functions change them with `global`. Start the first paragraph
   from `if __name__ == "__main__":`.
4. Never use float. Every numeric item is a decimal.Decimal. Write numeric
   constants as strings: Decimal("1.5"), never Decimal(1.5) or 1.5.
5. The data type table below was made by fixed rules. Follow it exactly: do
   not change any size, number of digits, decimal places or sign.
6. Items without a VALUE start as Decimal("0") (numeric) or spaces (text).
   VALUE ZERO / ZEROS means 0, VALUE SPACE / SPACES means all spaces.
7. Storing a value in a numeric item (MOVE, COMPUTE, ADD, SUBTRACT, MULTIPLY,
   DIVIDE, ACCEPT):
   - cut extra decimal places toward zero with
     value.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_DOWN);
     with ROUNDED use rounding=ROUND_HALF_UP instead;
   - drop integer digits beyond the item's integer digits (keep the low-order
     digits);
   - an unsigned item keeps only the absolute value.
   Compute the whole COMPUTE expression with full Decimal precision first and
   round or cut only when storing the result.
8. ACCEPT item reads one line of standard input without the newline, padded on
   the right with spaces or cut to the item's size. For a group item, split the
   line at the character positions in the table and give each child its piece.
   A numeric field read from text has an implied decimal point: "04550" in a
   PIC 9(3)V99 field is Decimal("45.50"). With a leading separate sign the first
   character is "+" or "-".
9. DISPLAY writes its operands joined without separators, then one newline. A
   text item is shown padded with spaces to its size. A group item is shown as
   the text of all its children (FILLER included) joined, each at its exact
   size. A numeric edited item is shown as the text it holds.
10. Moving a number to a numeric edited item formats it with the item's edit
    mask. Write one helper `edit(value: Decimal, mask: str) -> str` and use it
    for every numeric edited item. Mask symbols:
    - 9: always a digit;
    - Z: a digit, but a leading zero (left of the first non-zero digit and left
      of the decimal point) becomes a space;
    - , : printed as "," only when a digit is printed to its left, otherwise a
      space;
    - . : the decimal point;
    - a single "-" first or last: "-" when the value is negative, else a space;
    - a single "+" first or last: "+" or "-";
    - a single "$" first: "$".
    The value is first cut to the mask's digits like rule 7 (no sign is kept
    unless the mask has "-" or "+"). Examples: mask "ZZZ,ZZ9.99" shows 1234.5
    as "  1,234.50" and 7 as "      7.00"; mask "-ZZ9" shows -3 as "-  3" and 12
    as "  12".
11. Comparing a text item with a literal pads the shorter one with spaces. A
    level-88 condition is true when its parent item equals the condition's
    value; SET condition TO TRUE moves that value into the parent.
12. PERFORM paragraph calls the function. PERFORM UNTIL c ... END-PERFORM is
    `while not c:`. PERFORM VARYING x FROM a BY b UNTIL c: set x to a, then
    `while not c:` run the body and add b to x (storing x by rule 7).
    STOP RUN ends the program with sys.exit(0).

Data type table (positions are 1-based and inclusive, within the 01 record):

{{TYPE_TABLE}}

COBOL program:

```cobol
{{COBOL_SOURCE}}
```
