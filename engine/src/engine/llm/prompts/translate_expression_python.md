---
name: translate_expression_python
version: 1
---
Translate one COBOL {{KIND}} into a Python expression.

The rest of the program is already written by rules and is correct. For this
COBOL statement:

```cobol
{{STATEMENT}}
```

the rules wrote this line, and only {{PLACEHOLDER}} is missing:

```python
{{LINE}}
```

Translate the COBOL {{KIND}} `{{COBOL}}` into the Python expression that
replaces {{PLACEHOLDER}}. The data items in it:

{{NAMES}}

## Rules

1. Reply with only the expression, on one line, in one ```python block. No
   set_ call, no assignment, no if, no explanation.
2. A data item is a Python variable with the name listed above, holding a
   Decimal. Use every data item of the COBOL {{KIND}}, and no other name.
3. Numbers are Decimal. Write a decimal constant as Decimal("0.0825"); whole
   numbers stay plain, like 100. Never use float. Keep every number of the COBOL.
4. + - * / and parentheses mean the same in Python as in COBOL: keep the
   operators, their order and the parentheses exactly. ** is power.
5. A condition: compare numbers with < <= > >= == !=, and text only with
   same(a, "TEXT"). AND, OR and NOT become and, or and not. A condition name
   (level 88) is a call, like end_of_input().

## Examples

COBOL arithmetic expression `IN-QTY * IN-PRICE * 1.5` → `in_qty * in_price * Decimal("1.5")`

COBOL arithmetic expression `(WS-GROSS - WS-TAX) / 12` → `(ws_gross - ws_tax) / 12`

COBOL condition `WS-COUNT > 0 AND IN-CODE = 'X'` → `ws_count > 0 and same(in_code, "X")`
