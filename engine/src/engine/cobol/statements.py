"""Split a paragraph body into statements, with IF / EVALUATE / inline PERFORM nesting.

This is structure only, found by rules: where each statement starts and ends,
and which statements sit inside which block. It does not interpret a statement.
Paragraph mode uses it to translate a few statements by rule and to show the
model the rest of the paragraph in the same order.

Only the statements the samples need are known. Anything else (an unknown verb,
ON SIZE ERROR, AT END, NEXT SENTENCE, ...) raises :class:`NotStructuredError`, and
the caller then treats the paragraph as a whole, as before. It never guesses.
"""

from __future__ import annotations

from dataclasses import dataclass

from engine.cobol.data_division import Token, normalise_source, tokenize
from engine.cobol.procedure import Paragraph

VERBS = frozenset(
    {
        "ACCEPT", "ADD", "COMPUTE", "CONTINUE", "DISPLAY", "DIVIDE", "EVALUATE", "IF",
        "MOVE", "MULTIPLY", "PERFORM", "SET", "STOP", "SUBTRACT",
    }
)  # fmt: skip
# Words that start a nested clause with statements of its own; not structured here.
_REFUSED = frozenset(
    {"SIZE", "OVERFLOW", "EXCEPTION", "INVALID", "AT", "SENTENCE", "GO", "GOBACK", "EXIT"}
)
_ENDS = frozenset({"END-IF", "END-EVALUATE", "END-PERFORM"})
# Other scope terminators: they close statements this splitter does not structure.
_OTHER_ENDS = frozenset(
    {
        "END-ACCEPT", "END-ADD", "END-CALL", "END-COMPUTE", "END-DELETE", "END-DISPLAY",
        "END-DIVIDE", "END-EXEC", "END-MULTIPLY", "END-READ", "END-RETURN", "END-REWRITE",
        "END-SEARCH", "END-START", "END-STRING", "END-SUBTRACT", "END-UNSTRING", "END-WRITE",
    }
)  # fmt: skip


class NotStructuredError(ValueError):
    """The paragraph uses something the statement splitter does not know."""


@dataclass(frozen=True)
class Simple:
    """One statement, its verb first."""

    words: tuple[Token, ...]

    @property
    def verb(self) -> str:
        return self.words[0].text


@dataclass(frozen=True)
class Branch:
    header: tuple[Token, ...]  # () for the THEN part of an IF; (ELSE,) or (WHEN, ...)
    body: tuple[Statement, ...]


@dataclass(frozen=True)
class Block:
    """IF, EVALUATE or an inline PERFORM ... END-PERFORM."""

    header: tuple[Token, ...]  # IF condition / EVALUATE subject / PERFORM phrase
    branches: tuple[Branch, ...]

    @property
    def verb(self) -> str:
        return self.header[0].text


Statement = Simple | Block


def paragraph_tokens(source: str, paragraph: Paragraph) -> list[Token]:
    """The tokens of ``paragraph``'s body, without its header sentence."""
    tokens = tokenize(normalise_source(source))
    for index in range(len(tokens) - 1):
        token = tokens[index]
        if (
            token.line == paragraph.line
            and token.text == paragraph.name
            and tokens[index + 1].text == "."
        ):
            body = tokens[index + 2 :]
            return [t for t in body if t.line <= paragraph.end_line]
    raise NotStructuredError(f"paragraph {paragraph.name} not found at line {paragraph.line}")


def split_statements(tokens: list[Token], paragraphs: frozenset[str]) -> tuple[Statement, ...]:
    """The statements of a paragraph body. ``paragraphs`` are the program's paragraph
    names, which tell an out-of-line PERFORM from an inline one."""
    for token in tokens:
        if not token.literal and token.text in _REFUSED | _OTHER_ENDS:
            raise NotStructuredError(f"line {token.line}: {token.text} is not structured by rules")
    parser = _Parser(tokens, paragraphs)
    statements: list[Statement] = []
    while not parser.done:
        if parser.word == ".":
            parser.pos += 1
            continue
        statements += parser.sequence(frozenset())
        if not parser.done and parser.word != ".":
            raise NotStructuredError(f"line {parser.token.line}: unexpected {parser.word}")
    return tuple(statements)


def words_of(tokens: tuple[Token, ...]) -> str:
    """The tokens as one line of COBOL text."""
    return " ".join(t.text for t in tokens)


class _Parser:
    def __init__(self, tokens: list[Token], paragraphs: frozenset[str]) -> None:
        self.tokens = tokens
        self.paragraphs = paragraphs
        self.pos = 0

    @property
    def done(self) -> bool:
        return self.pos >= len(self.tokens)

    @property
    def token(self) -> Token:
        return self.tokens[self.pos]

    @property
    def word(self) -> str:
        token = self.token
        return "'" if token.literal else token.text

    def _at_verb(self) -> bool:
        return not self.done and not self.token.literal and self.token.text in VERBS

    def _until(self, stops: frozenset[str]) -> tuple[Token, ...]:
        """Tokens up to the next verb, a stop word or a period."""
        start = self.pos
        while not self.done and not self._at_verb() and self.word not in stops | {"."}:
            self.pos += 1
        return tuple(self.tokens[start : self.pos])

    def sequence(self, stops: frozenset[str]) -> list[Statement]:
        found: list[Statement] = []
        while not self.done and self.word not in stops | {"."}:
            found.append(self.statement(stops))
        return found

    def statement(self, outer: frozenset[str]) -> Statement:
        if not self._at_verb():
            raise NotStructuredError(
                f"line {self.token.line}: {self.word} does not start a statement"
            )
        verb = self.token.text
        if verb == "IF":
            return self._if(outer)
        if verb == "EVALUATE":
            return self._evaluate(outer)
        if verb == "PERFORM" and not self._out_of_line():
            return self._inline_perform(outer)
        self.pos += 1
        stops = outer | {"ELSE", "WHEN"} | _ENDS
        return Simple((self.tokens[self.pos - 1], *self._until(stops)))

    def _out_of_line(self) -> bool:
        following = self.tokens[self.pos + 1] if self.pos + 1 < len(self.tokens) else None
        return following is not None and not following.literal and following.text in self.paragraphs

    def _if(self, outer: frozenset[str]) -> Block:
        first = self.token
        self.pos += 1
        condition = tuple(t for t in self._until(frozenset()) if t.text != "THEN" or t.literal)
        if not condition:
            raise NotStructuredError(f"line {first.line}: IF without a condition")
        then = self.sequence(outer | {"ELSE", "END-IF"})
        branches = [Branch((), tuple(then))]
        if not self.done and self.word == "ELSE":
            else_token = self.token
            self.pos += 1
            branches.append(Branch((else_token,), tuple(self.sequence(outer | {"END-IF"}))))
        if not self.done and self.word == "END-IF":
            self.pos += 1
        return Block((first, *condition), tuple(branches))

    def _evaluate(self, outer: frozenset[str]) -> Block:
        first = self.token
        self.pos += 1
        subject = self._until(frozenset({"WHEN"}))
        if self.done or self.word != "WHEN":
            raise NotStructuredError(f"line {first.line}: EVALUATE without WHEN")
        branches: list[Branch] = []
        while not self.done and self.word == "WHEN":
            when = self.token
            self.pos += 1
            header = (when, *self._until(frozenset({"WHEN"})))
            body = self.sequence(outer | {"WHEN", "END-EVALUATE"})
            branches.append(Branch(header, tuple(body)))
        if not self.done and self.word == "END-EVALUATE":
            self.pos += 1
        return Block((first, *subject), tuple(branches))

    def _inline_perform(self, outer: frozenset[str]) -> Block:
        first = self.token
        self.pos += 1
        phrase = self._until(frozenset())
        body = self.sequence(outer | {"END-PERFORM"})
        if self.done or self.word != "END-PERFORM":
            raise NotStructuredError(f"line {first.line}: inline PERFORM without END-PERFORM")
        self.pos += 1
        return Block((first, *phrase), (Branch((), tuple(body)),))
