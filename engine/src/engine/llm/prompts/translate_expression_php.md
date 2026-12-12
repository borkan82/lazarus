---
name: translate_expression_php
version: 1
---
Translate one COBOL {{KIND}} into a PHP expression.

The rest of the program is already written by rules and is correct. For this
COBOL statement:

```cobol
{{STATEMENT}}
```

the rules wrote this line, and only {{PLACEHOLDER}} is missing:

```php
{{LINE}}
```

Translate the COBOL {{KIND}} `{{COBOL}}` into the PHP expression that replaces
{{PLACEHOLDER}}. The data items in it:

{{NAMES}}

## Rules

1. Reply with only the expression, on one line, in one ```php block. No set_
   call, no assignment, no if, no explanation.
2. A data item is a PHP variable with the name listed above, holding a number
   string. Use every data item of the COBOL {{KIND}}, and no other variable.
3. Numbers are strings, and arithmetic uses functions only, never + - * /:
   add($a, $b, ...) and mul($a, $b, ...) take any number of arguments, sub($a, $b)
   and div($a, $b) exactly two. Write a decimal constant as a string, '0.0825';
   whole numbers stay plain, like 100. Never use float. Keep every number of the
   COBOL.
4. Keep the COBOL order of operations: * and / before + and -, left to right,
   and parentheses first. A + B * C is add($a, mul($b, $c)). A - B - C is
   sub(sub($a, $b), $c). A * B / C is div(mul($a, $b), $c).
5. A condition: compare numbers with cmp($a, $b), which gives -1, 0 or 1 (A > B
   is cmp($a, $b) > 0), and text only with same($a, 'TEXT'). AND, OR and NOT
   become &&, || and !. A condition name (level 88) is a call, like
   end_of_input().

## Examples

COBOL arithmetic expression `IN-QTY * IN-PRICE * 1.5` → `mul($in_qty, $in_price, '1.5')`

COBOL arithmetic expression `(WS-GROSS - WS-TAX) / 12` → `div(sub($ws_gross, $ws_tax), 12)`

COBOL condition `WS-COUNT > 0 AND IN-CODE = 'X'` → `cmp($ws_count, 0) > 0 && same($in_code, 'X')`
