---
name: explain
version: 1
---
Explain the COBOL program at the end to a developer who has never read COBOL
and has to maintain or replace it.

Reply with one JSON object and nothing else, in this shape:

{"program": "...", "paragraphs": {"PARAGRAPH-NAME": "...", ...}}

- "program": what the program does as a whole, in 3 to 6 sentences: its
  purpose, what it reads, what it calculates and what it prints. Mention the
  business rules (limits, rates, rounding, what happens to bad or empty input).
- "paragraphs": one entry for every paragraph in the list below, with exactly
  that name, in that order. Each value says in 1 to 3 sentences what that
  paragraph does and why, not how each statement works.

## Rules

1. Describe only what the code does. Do not guess at anything that is not in
   the program, and do not suggest changes.
2. Name data items and paragraphs exactly as they are written in the program,
   in capitals with hyphens (WS-TOTAL, READ-LINE). Never make up a name.
3. Say how numbers behave where it matters, using the data type table: how
   many digits and decimal places a field has, ROUNDED (half away from zero)
   or cut off, and that COBOL silently drops digits that do not fit.
4. Plain sentences: no Markdown, no code, no line breaks inside a value.

## Paragraphs

Found by rules, in source order, with the paragraphs each one PERFORMs:

{{PARAGRAPHS}}

## Data type table

The types come from fixed rules:

{{TYPE_TABLE}}

## COBOL program

```cobol
{{COBOL_SOURCE}}
```
