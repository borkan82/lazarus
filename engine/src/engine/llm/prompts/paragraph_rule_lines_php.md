---
name: paragraph_rule_lines_php
version: 1
---

## Start from this body

Rules already translated part of this paragraph. Start from this body of
`function {{FUNCTION}}(): void`. Every line that is not a // comment is
correct: keep it exactly as it is, in the same order and inside the same block.
Replace each // comment with the translation of the COBOL statement it shows,
at the same indentation, following the rules above:

- // IF condition becomes `if (...) {` for the block below it, and // ELSE
  becomes `} else {`.
- // EVALUATE is dropped; each // WHEN below it becomes `if (...) {`,
  `} elseif (...) {` or `} else {`.
- // PERFORM UNTIL condition becomes `while (...) {` for the block below it.
- // END-IF, // END-EVALUATE and // END-PERFORM become `}`.

```php
{{OUTLINE}}
```

Reply with the whole body, every comment replaced, in one ```php block.
