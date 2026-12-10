---
name: repair_paragraph_php
version: 1
---
{{TASK}}

## Your previous answer

```php
{{PREVIOUS_BODY}}
```

## What went wrong

The whole program, with your answer as the body of
`function {{FUNCTION}}(): void`, was run on the same standard input as the
COBOL program and is not equivalent:

{{FAILURE}}

Everything listed above comes from rules and is correct. Find the mistake in
your body and fix it, following all the rules. Reply with the corrected body of
`function {{FUNCTION}}(): void` only, in one ```php block.
