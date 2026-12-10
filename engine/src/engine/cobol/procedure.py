"""Find the paragraphs of the PROCEDURE DIVISION and what each one PERFORMs.

This is structure only, found by rules: names, line ranges and out-of-line
PERFORM targets. It does not interpret statements. The explain step uses it to
tell the model which paragraphs exist and to check that every one is explained.
"""

from __future__ import annotations

from dataclasses import dataclass

from engine.cobol.data_division import (
    Token,
    check_unsupported,
    find_division,
    normalise_source,
    tokenize,
)
from engine.cobol.datatypes import PictureError, UnsupportedConstructError

# Statements that can stand alone as a whole sentence, so are not paragraph names.
_ONE_WORD_STATEMENTS = frozenset({"EXIT", "GOBACK", "CONTINUE"})


@dataclass(frozen=True)
class Paragraph:
    name: str
    line: int  # line of the paragraph header
    end_line: int  # last line with code before the next paragraph
    performs: tuple[str, ...]  # paragraphs it PERFORMs out of line, in first-call order


def read_paragraphs(source: str) -> list[Paragraph]:
    """Return the paragraphs of a program, in source order.

    Raises :class:`UnsupportedConstructError` for anything the rules do not
    handle yet (sections, declaratives, PERFORM ... THRU, code before the first
    paragraph), like the rest of the reader.
    """
    tokens = tokenize(normalise_source(source))
    check_unsupported(tokens)
    start = find_division(tokens, "PROCEDURE")
    if start is None:
        return []

    sentences = _sentences(tokens[start + 3 :])
    names = [s[0].text for s in sentences if _is_header(s)]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise PictureError(f"paragraph name used twice: {', '.join(duplicates)}")
    known = frozenset(names)

    paragraphs: list[Paragraph] = []
    header: Token | None = None
    body: list[Token] = []
    for sentence in sentences:
        _reject_structure(sentence)
        if _is_header(sentence):
            if header is not None:
                paragraphs.append(_paragraph(header, body, known))
            header, body = sentence[0], []
            continue
        if header is None:
            raise UnsupportedConstructError(
                "statements before the first paragraph",
                f"line {sentence[0].line}: put them in a named paragraph",
            )
        body.extend(sentence)
    if header is not None:
        paragraphs.append(_paragraph(header, body, known))
    return paragraphs


def _sentences(tokens: list[Token]) -> list[list[Token]]:
    """Split into sentences; each keeps its closing '.' token for its line number."""
    sentences: list[list[Token]] = []
    current: list[Token] = []
    for token in tokens:
        current.append(token)
        if token.text == "." and not token.literal:
            if len(current) > 1:
                sentences.append(current)
            current = []
    if current:
        raise PictureError(f"line {current[0].line}: the last sentence does not end with '.'")
    return sentences


def _is_header(sentence: list[Token]) -> bool:
    """A paragraph header is a sentence of one word that is not a statement."""
    if len(sentence) != 2:
        return False
    word = sentence[0]
    return not word.literal and word.text not in _ONE_WORD_STATEMENTS


def _reject_structure(sentence: list[Token]) -> None:
    words = [t.text for t in sentence if not t.literal]
    if len(sentence) == 3 and words[1:] == ["SECTION", "."]:
        raise UnsupportedConstructError(
            "sections in the PROCEDURE DIVISION", f"{words[0]} SECTION, line {sentence[0].line}"
        )
    if "DECLARATIVES" in words:
        raise UnsupportedConstructError("DECLARATIVES", f"line {sentence[0].line}")


def _paragraph(header: Token, body: list[Token], known: frozenset[str]) -> Paragraph:
    performs: list[str] = []
    for index, token in enumerate(body[:-1]):
        if token.literal or token.text != "PERFORM":
            continue
        target = body[index + 1]
        if target.literal or target.text not in known:
            continue  # inline PERFORM (UNTIL, VARYING, n TIMES, ...)
        after = body[index + 2].text if index + 2 < len(body) else ""
        if after in ("THRU", "THROUGH"):
            raise UnsupportedConstructError("PERFORM ... THRU", f"line {token.line}")
        if target.text not in performs:
            performs.append(target.text)
    end_line = body[-1].line if body else header.line
    return Paragraph(header.text, header.line, end_line, tuple(performs))
