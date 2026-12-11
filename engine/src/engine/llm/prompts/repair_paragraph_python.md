---
name: repair_paragraph_python
version: 2
---
{{TASK}}

## Your previous answer

```python
{{PREVIOUS_BODY}}
```

## What went wrong

Your answer was checked as the body of `def {{FUNCTION}}():`. If it says your reply
could not be used, rules refused your body before anything ran: fix exactly
the line it quotes. Otherwise the whole program was run on the same standard
input as the COBOL program and is not equivalent.

{{FAILURE}}

Everything listed above comes from rules and is correct. Find the mistake in
your body and fix it, following all the rules. Reply with the corrected body of
`def {{FUNCTION}}():` only, in one ```python block.
