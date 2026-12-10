---
name: repair_paragraph_python
version: 1
---
{{TASK}}

## Your previous answer

```python
{{PREVIOUS_BODY}}
```

## What went wrong

The whole program, with your answer as the body of `def {{FUNCTION}}():`, was
run on the same standard input as the COBOL program and is not equivalent:

{{FAILURE}}

Everything listed above comes from rules and is correct. Find the mistake in
your body and fix it, following all the rules. Reply with the corrected body of
`def {{FUNCTION}}():` only, in one ```python block.
