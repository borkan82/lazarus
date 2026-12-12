"""Expression mode: rules write a whole paragraph body, the model only fills holes.

A *plan* is the body of one paragraph written by rules, with a hole wherever
rules cannot translate exactly: the arithmetic expression of a COMPUTE, or a
condition that is not a simple comparison. The model is asked for each hole
on its own and answers with one expression, which :mod:`expression_checks`
checks before it goes in. Statements, their order, blocks and loops all come
from rules, so the model has nothing to drop or reorder.

A paragraph with any statement the planner does not know (PERFORM n TIMES, an
inexact MOVE, a COMPUTE with several targets, ...) has no plan, and paragraph
mode translates it as a whole instead. Nothing is approximated.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Literal, Protocol

from engine.cobol.data_division import Token
from engine.cobol.procedure import Paragraph
from engine.cobol.statements import (
    Block,
    NotStructuredError,
    Simple,
    Statement,
    paragraph_tokens,
    split_statements,
    words_of,
)
from engine.translate.rule_lines import (
    INDENT,
    PhpSyntax,
    PythonSyntax,
    accept_lines,
    condition,
    numeric_operand,
    operand,
    set_true_lines,
    varying,
)
from engine.translate.skeleton import Field, Kind, Layout, ident

HoleKind = Literal["expression", "condition"]
_MARK = "\x00H{}\x00"
_MARK_RE = re.compile("\x00H(\\d+)\x00")
_NUMBER = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)$")
_ARITHMETIC = frozenset({"+", "-", "*", "/", "**", "(", ")"})
_LOGIC = frozenset(
    {
        "AND", "OR", "NOT", "IS", "=", ">", "<", ">=", "<=", "GREATER", "LESS", "EQUAL",
        "THAN", "TO", "(", ")", "ZERO", "ZEROS", "ZEROES", "SPACE", "SPACES",
    }
)  # fmt: skip


class Unplannable(ValueError):  # noqa: N818 - control flow, never shown as an error
    """A statement the planner does not translate: the paragraph falls back."""


@dataclass(frozen=True)
class Hole:
    kind: HoleKind
    cobol: str  # the COBOL expression or condition
    statement: str  # the whole COBOL statement it is part of
    line: str  # the target-language line, with the hole shown as <EXPRESSION> / <CONDITION>
    names: tuple[str, ...]  # idents of the data items it mentions (fields)
    calls: tuple[str, ...]  # functions it may call: groups and condition names it mentions
    literals: tuple[str, ...]  # its numeric literals, as written in COBOL

    @property
    def placeholder(self) -> str:
        return "<EXPRESSION>" if self.kind == "expression" else "<CONDITION>"


@dataclass(frozen=True)
class Plan:
    lines: tuple[str, ...]  # the body, with a mark for each hole
    holes: tuple[Hole, ...]

    def render(self, answers: list[str]) -> str:
        """The body with every hole filled; ``answers`` in hole order."""
        if len(answers) != len(self.holes):
            raise ValueError(f"{len(self.holes)} holes, {len(answers)} answers")
        return "\n".join(
            _MARK_RE.sub(lambda m: answers[int(m.group(1))], line) for line in self.lines
        )

    @property
    def shown(self) -> str:
        """The body with the holes as placeholders, for messages and tests."""
        return self.render([h.placeholder for h in self.holes])


class PlanPython(PythonSyntax):
    def plus(self, terms: list[str]) -> str:
        return " + ".join(terms)

    def minus(self, start: str, terms: list[str]) -> str:
        return " - ".join([start, *terms])

    def setter(self, name: str, value: str, rounded: bool) -> str:
        return f"set_{name}({value}, rounded=True)" if rounded else f"set_{name}({value})"

    def if_open(self, test: str) -> str:
        return f"if {test}:"

    def elif_open(self, test: str) -> str:
        return f"elif {test}:"

    def else_open(self) -> str:
        return "else:"

    def block_close(self) -> str | None:
        return None

    def empty_block(self) -> str | None:
        return "pass"

    def any_of(self, tests: list[str]) -> str:
        return " or ".join(f"({t})" for t in tests) if len(tests) > 1 else tests[0]

    def times(self, a: str, b: str) -> str:
        return f"{a} * {b}"

    def divided(self, a: str, b: str) -> str:
        return f"{a} / {b}"


class PlanPhp(PhpSyntax):
    def plus(self, terms: list[str]) -> str:
        return terms[0] if len(terms) == 1 else f"add({', '.join(terms)})"

    def minus(self, start: str, terms: list[str]) -> str:
        return f"sub({start}, {self.plus(terms)})"

    def setter(self, name: str, value: str, rounded: bool) -> str:
        return f"set_{name}({value}, rounded: true)" if rounded else f"set_{name}({value})"

    def if_open(self, test: str) -> str:
        return f"if ({test}) {{"

    def elif_open(self, test: str) -> str:
        return f"}} elseif ({test}) {{"

    def else_open(self) -> str:
        return "} else {"

    def block_close(self) -> str | None:
        return "}"

    def empty_block(self) -> str | None:
        return None

    def any_of(self, tests: list[str]) -> str:
        return " || ".join(f"({t})" for t in tests) if len(tests) > 1 else tests[0]

    def times(self, a: str, b: str) -> str:
        return f"mul({a}, {b})"

    def divided(self, a: str, b: str) -> str:
        return f"div({a}, {b})"


PlanSyntax = PlanPython | PlanPhp
PYTHON = PlanPython()
PHP = PlanPhp()


def plan(source: str, paragraph: Paragraph, layout: Layout, syntax: PlanSyntax) -> Plan | None:
    """The rule-written body of ``paragraph``, or None when it has an unknown statement."""
    names = frozenset(p.name for p in layout.paragraphs)
    try:
        statements = split_statements(paragraph_tokens(source, paragraph), names)
        writer = _Planner(layout, syntax)
        writer.block(statements, 0)
    except (NotStructuredError, Unplannable):
        return None
    lines = writer.lines or [syntax.empty_block() or f"{syntax.comment} (empty paragraph)"]
    shown = Plan(tuple(lines), tuple(writer.holes)).shown.splitlines()
    holes = []
    for index, draft in enumerate(writer.holes):
        mark = _MARK.format(index)
        line = next(n for n, text in enumerate(lines) if mark in text)
        holes.append(replace(draft, line=shown[line].strip()))
    return Plan(tuple(lines), tuple(holes))


@dataclass
class _Planner:
    layout: Layout
    syntax: PlanSyntax
    lines: list[str] = field(default_factory=list)
    holes: list[Hole] = field(default_factory=list)

    @property
    def fields(self) -> dict[str, Field]:
        return {f.cobol: f for f in self.layout.fields}

    def emit(self, depth: int, text: str) -> None:
        self.lines.append(INDENT * depth + text)

    def statement(self, depth: int, code: str) -> None:
        self.emit(depth, self.syntax.statement(code))

    def block(self, statements: tuple[Statement, ...], depth: int) -> None:
        before = len(self.lines)
        for statement in statements:
            if isinstance(statement, Simple):
                self.simple(statement, depth)
            else:
                self.compound(statement, depth)
        if len(self.lines) == before and depth > 0:
            empty = self.syntax.empty_block()
            if empty is not None:
                self.emit(depth, empty)

    # --- simple statements -------------------------------------------------

    def simple(self, statement: Simple, depth: int) -> None:
        syntax, layout = self.syntax, self.layout
        verb = statement.verb
        lines = (
            accept_lines(statement, layout)
            or set_true_lines(statement, layout)
            or move_lines(statement, layout, syntax)
            or arithmetic_lines(statement, layout, syntax)
            or display_lines(statement, layout, syntax)
        )
        if lines:
            for line in lines:
                self.statement(depth, line)
            return
        words = [t.text for t in statement.words]
        if words == ["STOP", "RUN"]:
            self.statement(depth, "stop_run()")
        elif words == ["CONTINUE"]:
            pass
        elif verb == "COMPUTE":
            self.compute(statement, depth)
        elif verb == "PERFORM":
            self.perform(statement, depth)
        else:
            raise Unplannable(words_of(statement.words))

    def compute(self, statement: Simple, depth: int) -> None:
        words = statement.words
        texts = [t.text if not t.literal else "'" for t in words]
        if "=" not in texts:
            raise Unplannable("COMPUTE without =")
        at = texts.index("=")
        targets = words[1:at]
        rounded = len(targets) == 2 and targets[1].text == "ROUNDED"
        if len(targets) != (2 if rounded else 1) or targets[0].literal:
            raise Unplannable("COMPUTE with several targets")
        target = self.fields.get(targets[0].text)
        if target is None or target.kind not in (Kind.NUMERIC, Kind.EDITED):
            raise Unplannable("COMPUTE into a non-numeric item")
        if rounded and target.kind is Kind.EDITED:
            raise Unplannable("COMPUTE ROUNDED into an edited item")
        expression = words[at + 1 :]
        if not expression:
            raise Unplannable("COMPUTE without an expression")
        mark = self.hole("expression", expression, statement.words)
        self.statement(depth, self.syntax.setter(target.ident, mark, rounded))

    def perform(self, statement: Simple, depth: int) -> None:
        words = statement.words
        target = ident(words[1].text)
        rest = [t.text for t in words[2:]]
        if not rest:
            self.statement(depth, f"{target}()")
            return
        if "VARYING" in rest:
            self.loop(statement.words, depth, lambda d: self.statement(d, f"{target}()"))
            return
        if rest[0] == "UNTIL":
            test = self.test(words[3:], statement.words, depth)
            self.emit(depth, self.syntax.loop_open(test))
            self.statement(depth + 1, f"{target}()")
            self.close(depth)
            return
        raise Unplannable(words_of(words))

    # --- blocks ----------------------------------------------------------------

    def compound(self, block: Block, depth: int) -> None:
        if block.verb == "IF":
            self.if_block(block, depth)
        elif block.verb == "EVALUATE":
            self.evaluate(block, depth)
        else:
            self.inline_perform(block, depth)

    def if_block(self, block: Block, depth: int) -> None:
        test = self.test(block.header[1:], block.header, depth)
        self.emit(depth, self.syntax.if_open(test))
        self.block(block.branches[0].body, depth + 1)
        if len(block.branches) > 1:
            self.emit(depth, self.syntax.else_open())
            self.block(block.branches[1].body, depth + 1)
        self.close(depth)

    def evaluate(self, block: Block, depth: int) -> None:
        subject = block.header[1:]
        pending: list[str] = []
        first = True
        for index, branch in enumerate(block.branches):
            when = branch.header[1:]
            is_other = [t.text for t in when] == ["OTHER"]
            if is_other:
                if pending or index != len(block.branches) - 1:
                    raise Unplannable("WHEN OTHER must come last, alone")
                if first:
                    raise Unplannable("EVALUATE with only WHEN OTHER")
                self.emit(depth, self.syntax.else_open())
                self.block(branch.body, depth + 1)
                continue
            pending.append(self._when_test(subject, when, block, depth))
            if not branch.body and index != len(block.branches) - 1:
                continue  # WHEN a WHEN b statement: one test for both
            test = self.syntax.any_of(pending)
            pending = []
            self.emit(depth, self.syntax.if_open(test) if first else self.syntax.elif_open(test))
            first = False
            self.block(branch.body, depth + 1)
        self.close(depth)

    def _when_test(
        self, subject: tuple[Token, ...], when: tuple[Token, ...], block: Block, depth: int
    ) -> str:
        if any(not t.literal and t.text in ("THRU", "THROUGH", "ALSO") for t in when):
            raise Unplannable("WHEN ... THRU / ALSO")
        if [t.text for t in subject] == ["TRUE"]:
            return self.test(when, block.header, depth)
        if len(subject) != 1 or len(when) != 1:
            raise Unplannable("EVALUATE subject or WHEN value is not a single operand")
        equals = Token("=", subject[0].line)
        test = condition((subject[0], equals, when[0]), self.layout, self.syntax)
        if test is None:
            raise Unplannable("EVALUATE value that is not a simple comparison")
        return test

    def inline_perform(self, block: Block, depth: int) -> None:
        words = [t.text for t in block.header[1:]]
        body = block.branches[0].body
        if "VARYING" in words:
            self.loop(block.header, depth, lambda d: self.block(body, d))
            return
        if words and words[0] == "UNTIL":
            test = self.test(block.header[2:], block.header, depth)
            self.emit(depth, self.syntax.loop_open(test))
            self.block(body, depth + 1)
            self.close(depth)
            return
        raise Unplannable(words_of(block.header))

    def loop(self, header: tuple[Token, ...], depth: int, body: _Body) -> None:
        found = varying(header, self.layout, self.syntax)
        if found is None:
            raise Unplannable(words_of(header))
        syntax = self.syntax
        self.statement(depth, f"set_{found.counter}({found.start})")
        self.emit(depth, syntax.loop_open(found.test))
        body(depth + 1)
        self.emit(depth + 1, syntax.increment(found.counter, found.by))
        self.close(depth)

    def close(self, depth: int) -> None:
        closing = self.syntax.block_close()
        if closing is not None:
            self.emit(depth, closing)

    # --- conditions and holes ------------------------------------------------

    def test(self, tokens: tuple[Token, ...], statement: tuple[Token, ...], depth: int) -> str:
        """A condition by rules, or a hole the model fills."""
        tokens = tuple(t for t in tokens if t.literal or t.text != "THEN")
        if not tokens:
            raise Unplannable("empty condition")
        simple = condition(tokens, self.layout, self.syntax)
        if simple is not None:
            return simple
        return self.hole("condition", tokens, statement)

    def hole(
        self,
        kind: HoleKind,
        tokens: tuple[Token, ...],
        statement: tuple[Token, ...],
    ) -> str:
        """A mark for a new hole; its line is filled in once the body is written."""
        fields = {f.cobol: f for f in self.layout.fields}
        callable_ = {g.cobol: g.ident for g in self.layout.groups}
        if kind == "condition":
            callable_.update({c.cobol: c.ident for c in self.layout.conditions})
        allowed = _ARITHMETIC if kind == "expression" else _ARITHMETIC | _LOGIC
        names: list[str] = []
        calls: list[str] = []
        literals: list[str] = []
        for token in tokens:
            if token.literal:
                if kind == "expression":
                    raise Unplannable("text literal in an arithmetic expression")
                continue
            for piece in _pieces(token.text):
                if piece in allowed:
                    continue
                if _NUMBER.match(piece):
                    literals.append(piece)
                elif piece in fields and (
                    kind == "condition" or fields[piece].kind is Kind.NUMERIC
                ):
                    if fields[piece].ident not in names:
                        names.append(fields[piece].ident)
                elif piece in callable_ and kind == "condition":
                    if callable_[piece] not in calls:
                        calls.append(callable_[piece])
                else:
                    raise Unplannable(f"{piece} in a {kind}")
        mark = _MARK.format(len(self.holes))
        self.holes.append(
            Hole(
                kind,
                words_of(tokens),
                words_of(statement),
                "",
                tuple(names),
                tuple(calls),
                tuple(literals),
            )
        )
        return mark


def _pieces(word: str) -> list[str]:
    """A COBOL word split at * / ( ) written without spaces; '-' stays in names."""
    if word in _ARITHMETIC or _NUMBER.match(word):
        return [word]
    return [p for p in re.split(r"(\*\*|\*|/|\(|\))", word) if p]


class _Body(Protocol):
    def __call__(self, depth: int) -> None: ...


# --- statements rules translate completely -------------------------------------


def move_lines(statement: Simple, layout: Layout, syntax: PlanSyntax) -> list[str]:
    """MOVE A TO B C ..., when every move is exact: a number into a numeric or
    edited item, text into a text item or a group. Anything else (ZERO into text,
    a number into text, text into a number, ALL, ...) is not planned."""
    words = statement.words
    if statement.verb != "MOVE" or len(words) < 4 or words[2].literal or words[2].text != "TO":
        return []
    source = operand(words[1], layout, syntax)
    if source is None:
        return []
    kind, value = source
    lines: list[str] = []
    for token in words[3:]:
        target = _receiver(token, layout)
        if target is None or kind not in target[1]:
            return []
        lines.append(syntax.setter(target[0], value, rounded=False))
    return lines


def _receiver(token: Token, layout: Layout) -> tuple[str, frozenset[str]] | None:
    """(ident, the operand kinds it takes exactly) of a MOVE target."""
    if token.literal:
        return None
    for f in layout.fields:
        if f.cobol == token.text:
            takes = "text" if f.kind is Kind.TEXT else "number"
            return f.ident, frozenset({takes})
    for g in layout.groups:
        if g.cobol == token.text:
            return g.ident, frozenset({"text"})
    return None


def arithmetic_lines(statement: Simple, layout: Layout, syntax: PlanSyntax) -> list[str]:
    """ADD, SUBTRACT, MULTIPLY and DIVIDE in their plain forms, with ROUNDED on a
    numeric receiving item:

    ADD A B TO X Y, ADD A B GIVING Z, ADD A TO B GIVING Z,
    SUBTRACT A B FROM X Y, SUBTRACT A B FROM X GIVING Z,
    MULTIPLY A BY X Y, MULTIPLY A BY B GIVING Z,
    DIVIDE A INTO X Y, DIVIDE A INTO B GIVING Z, DIVIDE A BY B GIVING Z.
    Every operand must be a numeric item or a numeric literal. CORRESPONDING,
    REMAINDER and anything else is not planned.
    """
    verb = statement.verb
    if verb in ("ADD", "SUBTRACT"):
        return _add_subtract(statement, layout, syntax)
    if verb in ("MULTIPLY", "DIVIDE"):
        return _multiply_divide(statement, layout, syntax)
    return []


def _add_subtract(statement: Simple, layout: Layout, syntax: PlanSyntax) -> list[str]:
    verb = statement.verb
    joiner = "TO" if verb == "ADD" else "FROM"
    words = [t.text if not t.literal else "'" for t in statement.words[1:]]
    tokens = statement.words[1:]
    if joiner not in words and "GIVING" not in words:
        return []
    split = words.index(joiner) if joiner in words else words.index("GIVING")
    fields = {f.cobol: f for f in layout.fields}
    operands = [numeric_operand(t, fields, syntax) for t in tokens[:split]]
    if not operands or any(o is None for o in operands):
        return []
    terms = [o for o in operands if o is not None]
    rest = tokens[split:]
    if rest[0].text == joiner and "GIVING" not in words:
        targets = _targets(rest[1:], fields, frozenset({Kind.NUMERIC}))
        if targets is None:
            return []
        lines = []
        for name, rounded in targets:
            var = syntax.variable(name)
            value = syntax.plus([var, *terms]) if verb == "ADD" else syntax.minus(var, terms)
            lines.append(syntax.setter(name, value, rounded))
        return lines
    giving = words.index("GIVING")
    middle = tokens[split:giving]
    if verb == "SUBTRACT" or middle:
        if len(middle) != 2 or middle[0].text != joiner:
            return []
        other = numeric_operand(middle[1], fields, syntax)
        if other is None:
            return []
        value = syntax.plus([*terms, other]) if verb == "ADD" else syntax.minus(other, terms)
    else:
        value = syntax.plus(terms)
    return _giving(tokens[giving + 1 :], fields, value, syntax)


def _multiply_divide(statement: Simple, layout: Layout, syntax: PlanSyntax) -> list[str]:
    verb = statement.verb
    tokens = statement.words[1:]
    words = [t.text if not t.literal else "'" for t in tokens]
    joiner = "BY" if verb == "MULTIPLY" else ("INTO" if "INTO" in words else "BY")
    if "REMAINDER" in words or len(words) < 3 or words[1] != joiner:
        return []
    fields = {f.cobol: f for f in layout.fields}
    first = numeric_operand(tokens[0], fields, syntax)
    if first is None:
        return []
    if "GIVING" not in words:
        if joiner == "BY" and verb == "DIVIDE":
            return []  # DIVIDE A BY B needs GIVING
        targets = _targets(tokens[2:], fields, frozenset({Kind.NUMERIC}))
        if targets is None:
            return []
        lines = []
        for name, rounded in targets:
            var = syntax.variable(name)
            value = syntax.times(var, first) if verb == "MULTIPLY" else syntax.divided(var, first)
            lines.append(syntax.setter(name, value, rounded))
        return lines
    if words.index("GIVING") != 3:
        return []
    second = numeric_operand(tokens[2], fields, syntax)
    if second is None:
        return []
    if verb == "MULTIPLY":
        value = syntax.times(first, second)
    elif joiner == "INTO":
        value = syntax.divided(second, first)
    else:
        value = syntax.divided(first, second)
    if verb == "DIVIDE" and isinstance(syntax, PlanPython) and _both_literal(tokens[0], tokens[2]):
        return []  # int / int would be a float in Python
    return _giving(tokens[4:], fields, value, syntax)


def _both_literal(a: Token, b: Token) -> bool:
    return bool(_NUMBER.match(a.text)) and bool(_NUMBER.match(b.text))


def _giving(
    tokens: tuple[Token, ...], fields: dict[str, Field], value: str, syntax: PlanSyntax
) -> list[str]:
    targets = _targets(tokens, fields, frozenset({Kind.NUMERIC, Kind.EDITED}))
    if targets is None:
        return []
    edited = {f.ident for f in fields.values() if f.kind is Kind.EDITED}
    if any(rounded and name in edited for name, rounded in targets):
        return []  # the edit() setter cannot round
    return [syntax.setter(name, value, rounded) for name, rounded in targets]


def _targets(
    tokens: tuple[Token, ...], fields: dict[str, Field], kinds: frozenset[Kind]
) -> list[tuple[str, bool]] | None:
    """Receiving items, each with whether it is ROUNDED; None if one is not allowed."""
    found: list[tuple[str, bool]] = []
    for token in tokens:
        if not token.literal and token.text == "ROUNDED" and found:
            found[-1] = (found[-1][0], True)
            continue
        item = None if token.literal else fields.get(token.text)
        if item is None or item.kind not in kinds:
            return None
        found.append((item.ident, False))
    return found or None


def display_lines(statement: Simple, layout: Layout, syntax: PlanSyntax) -> list[str]:
    """DISPLAY a b ...: one display() call, an argument per item. A numeric item
    shows as show_x(), a group as its characters, text and edited items as they are.
    UPON, NO ADVANCING and figurative constants are not planned."""
    if statement.verb != "DISPLAY" or len(statement.words) < 2:
        return []
    fields = {f.cobol: f for f in layout.fields}
    groups = {g.cobol: g.ident for g in layout.groups}
    parts: list[str] = []
    for token in statement.words[1:]:
        if token.literal:
            text = token.text
            quote, inner = text[0], text[1:-1]
            if quote in inner.replace(quote * 2, ""):
                return []
            parts.append(syntax.string(inner.replace(quote * 2, quote)))
        elif token.text in fields:
            item = fields[token.text]
            parts.append(
                f"show_{item.ident}()" if item.kind is Kind.NUMERIC else syntax.variable(item.ident)
            )
        elif token.text in groups:
            parts.append(f"{groups[token.text]}()")
        else:
            return []
    return [f"display({', '.join(parts)})"]
