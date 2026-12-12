"""Statements translated by rules inside a model-written paragraph body.

Three statements have exactly one right translation, and the model kept getting
them wrong: ACCEPT X is ``accept_x()``, SET C TO TRUE is ``set_c()``, and
PERFORM VARYING I FROM A BY B UNTIL C is ``set_i(a)``, a while loop on C, and
``set_i(i + b)`` at the end of the loop. Rules write those lines.

For a paragraph that has at least one of them, rules build an *outline*: the
starting body the model gets, with the rule lines as code and every other
statement as a comment that shows its COBOL, nested the same way. The model
replaces the comments. :meth:`Outline.problems` then checks, before anything
runs, that every rule line is still there, in order (and in Python inside its
loop). A paragraph with none of these statements, or one the statement
splitter cannot structure, has no outline and is translated as before.

A statement the rules cannot translate exactly (a VARYING whose UNTIL is not a
simple comparison, WITH TEST AFTER, ...) stays a comment: never approximated.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Protocol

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
from engine.translate.skeleton import Field, Group, Kind, Layout, ident

INDENT = "    "
_NUMBER = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)$")
_ZERO = frozenset({"ZERO", "ZEROS", "ZEROES"})
_SPACE = frozenset({"SPACE", "SPACES"})
_BARE_CALL = re.compile(r"^!?\w+\(\)$|^not \w+\(\)$")


@dataclass(frozen=True)
class RuleLine:
    text: str  # the code line, without indentation
    cobol: str  # the COBOL it translates, for messages
    line: int  # its index in Outline.lines
    inside: int | None = None  # index (in Outline.required) of the loop header it is in


@dataclass(frozen=True)
class Outline:
    lines: tuple[str, ...]
    required: tuple[RuleLine, ...]
    comment: str  # "#" or "//"
    check_indent: bool  # Python: a line inside a loop must be indented deeper than it

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def problems(self, body: str) -> str | None:
        """Why ``body`` lost a rule line, or None. Checked by rules before any run."""
        lines = body.splitlines()
        stripped = [line.strip() for line in lines]
        found: list[int] = []
        position = 0
        for rule in self.required:
            try:
                index = stripped.index(rule.text, position)
            except ValueError:
                where = "is missing" if rule.text not in stripped else "is out of order"
                return (
                    f"the line `{rule.text}` (rules translated {rule.cobol} so) {where}."
                    f" Keep every line of the starting body that is not a {self.comment}"
                    " comment exactly as it is, in the same order"
                )
            found.append(index)
            position = index + 1
        if self.check_indent:
            for rule, index in zip(self.required, found, strict=True):
                if rule.inside is None:
                    continue
                header = found[rule.inside]
                if _indent(lines[index]) <= _indent(lines[header]):
                    return (
                        f"the line `{rule.text}` must stay inside the loop"
                        f" `{self.required[rule.inside].text}`, indented under it,"
                        " as in the starting body"
                    )
        return self._dropped(lines, found)

    def _dropped(self, lines: list[str], found: list[int]) -> str | None:
        """Statements deleted instead of translated.

        Between two rule lines (and before the first, after the last), each
        comment that shows a COBOL statement becomes at least one line of code.
        END-IF, END-EVALUATE, END-PERFORM and EVALUATE itself become none.
        """
        outline_bounds = [-1, *(rule.line for rule in self.required), len(self.lines)]
        body_bounds = [-1, *found, len(lines)]
        for gap in range(len(outline_bounds) - 1):
            shown = self.lines[outline_bounds[gap] + 1 : outline_bounds[gap + 1]]
            wanted = [line.strip() for line in shown if self._statement_comment(line)]
            written = lines[body_bounds[gap] + 1 : body_bounds[gap + 1]]
            have = sum(1 for line in written if self._code(line))
            if have >= len(wanted):
                continue
            if gap == 0:
                where = f"before `{self.required[0].text}`"
            elif gap == len(self.required):
                where = f"after `{self.required[-1].text}`"
            else:
                where = f"between `{self.required[gap - 1].text}` and `{self.required[gap].text}`"
            listed = ", ".join(f"`{w}`" for w in wanted[:4]) + (", ..." if len(wanted) > 4 else "")
            return (
                f"the starting body has {len(wanted)} COBOL statement(s) {where} ({listed}),"
                f" but your body has only {have} line(s) of code there. Replace each"
                f" {self.comment} comment with its translation; never delete one"
            )
        return None

    def _statement_comment(self, line: str) -> bool:
        text = line.strip()
        if not text.startswith(self.comment + " "):
            return False
        word = text[len(self.comment) + 1 :].split(" ", 1)[0]
        return not word.startswith("END-") and word != "EVALUATE"

    def _code(self, line: str) -> bool:
        text = line.strip()
        return bool(text) and not text.startswith(self.comment) and text.strip("{} ") != ""


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


class Syntax(Protocol):
    comment: str
    check_indent: bool

    def statement(self, code: str) -> str: ...

    def number(self, literal: str) -> str: ...

    def string(self, text: str) -> str: ...

    def variable(self, name: str) -> str: ...

    def numeric_test(self, left: str, op: str, right: str) -> str: ...

    def text_test(self, left: str, right: str, negated: bool) -> str: ...

    def negate(self, test: str) -> str: ...

    def loop_open(self, test: str) -> str: ...

    def loop_close(self) -> str | None: ...

    def increment(self, name: str, by: str) -> str: ...


class PythonSyntax:
    comment = "#"
    check_indent = True

    def statement(self, code: str) -> str:
        return code

    def number(self, literal: str) -> str:
        return (
            literal.lstrip("+") if re.fullmatch(r"[+-]?\d+", literal) else f'Decimal("{literal}")'
        )

    def string(self, text: str) -> str:
        return json.dumps(text, ensure_ascii=False)

    def variable(self, name: str) -> str:
        return name

    def numeric_test(self, left: str, op: str, right: str) -> str:
        return f"{left} {'==' if op == '=' else op} {right}"

    def text_test(self, left: str, right: str, negated: bool) -> str:
        return f"{'not ' if negated else ''}same({left}, {right})"

    def negate(self, test: str) -> str:
        return f"not {test}"

    def loop_open(self, test: str) -> str:
        return f"while not {test}:" if _BARE_CALL.match(test) else f"while not ({test}):"

    def loop_close(self) -> str | None:
        return None

    def increment(self, name: str, by: str) -> str:
        return f"set_{name}({name} + {by})"


class PhpSyntax:
    comment = "//"
    check_indent = False

    def statement(self, code: str) -> str:
        return f"{code};"

    def number(self, literal: str) -> str:
        return literal.lstrip("+") if re.fullmatch(r"[+-]?\d+", literal) else f"'{literal}'"

    def string(self, text: str) -> str:
        return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"

    def variable(self, name: str) -> str:
        return f"${name}"

    def numeric_test(self, left: str, op: str, right: str) -> str:
        php_op = {"=": "===", "!=": "!=="}.get(op, op)
        return f"cmp({left}, {right}) {php_op} 0"

    def text_test(self, left: str, right: str, negated: bool) -> str:
        return f"{'!' if negated else ''}same({left}, {right})"

    def negate(self, test: str) -> str:
        return f"!{test}"

    def loop_open(self, test: str) -> str:
        return f"while (!{test}) {{" if _BARE_CALL.match(test) else f"while (!({test})) {{"

    def loop_close(self) -> str | None:
        return "}"

    def increment(self, name: str, by: str) -> str:
        return f"set_{name}(add(${name}, {by}));"


PYTHON = PythonSyntax()
PHP = PhpSyntax()


def outline(source: str, paragraph: Paragraph, layout: Layout, syntax: Syntax) -> Outline | None:
    """The starting body for ``paragraph``, or None when rules translate none of it."""
    names = frozenset(p.name for p in layout.paragraphs)
    try:
        statements = split_statements(paragraph_tokens(source, paragraph), names)
    except NotStructuredError:
        return None
    writer = _Writer(layout, syntax)
    writer.block(statements, 0)
    if not writer.required:
        return None
    return Outline(tuple(writer.lines), tuple(writer.required), syntax.comment, syntax.check_indent)


@dataclass
class _Writer:
    layout: Layout
    syntax: Syntax
    lines: list[str] = field(default_factory=list)
    required: list[RuleLine] = field(default_factory=list)

    def emit(self, depth: int, text: str) -> None:
        self.lines.append(INDENT * depth + text)

    def comment(self, depth: int, tokens: tuple[Token, ...]) -> None:
        self.emit(depth, f"{self.syntax.comment} {words_of(tokens)}")

    def rule(self, depth: int, text: str, cobol: str, inside: int | None = None) -> int:
        self.required.append(RuleLine(text, cobol, len(self.lines), inside))
        self.emit(depth, text)
        return len(self.required) - 1

    def block(self, statements: tuple[Statement, ...], depth: int) -> None:
        for statement in statements:
            if isinstance(statement, Simple):
                self.simple(statement, depth)
            else:
                self.compound(statement, depth)

    def simple(self, statement: Simple, depth: int) -> None:
        cobol = words_of(statement.words)
        lines = accept_lines(statement, self.layout) or set_true_lines(statement, self.layout)
        if lines:
            for line in lines:
                self.rule(depth, self.syntax.statement(line), cobol)
            return
        if statement.verb == "PERFORM":
            loop = varying(statement.words, self.layout, self.syntax)
            if loop is not None:
                target = statement.words[1].text
                self.loop(loop, depth, cobol, lambda d: self._call(d, target, cobol))
                return
        self.comment(depth, statement.words)

    def _call(self, depth: int, paragraph: str, cobol: str) -> None:
        self.rule(depth, self.syntax.statement(f"{ident(paragraph)}()"), cobol)

    def compound(self, block: Block, depth: int) -> None:
        if block.verb == "PERFORM":
            loop = varying(block.header, self.layout, self.syntax)
            if loop is not None:
                body = block.branches[0].body
                self.loop(loop, depth, words_of(block.header), lambda d: self.block(body, d))
                return
        self.comment(depth, block.header)
        for branch in block.branches:
            if branch.header:
                self.comment(depth, branch.header)
            self.block(branch.body, depth + 1)
        end = {"IF": "END-IF", "EVALUATE": "END-EVALUATE"}.get(block.verb, "END-PERFORM")
        self.emit(depth, f"{self.syntax.comment} {end}")

    def loop(self, loop: Loop, depth: int, cobol: str, body: _BodyWriter) -> None:
        syntax = self.syntax
        self.rule(depth, syntax.statement(f"set_{loop.counter}({loop.start})"), cobol)
        header = self.rule(depth, syntax.loop_open(loop.test), cobol)
        before = len(self.required)
        body(depth + 1)
        for index in range(before, len(self.required)):
            line = self.required[index]
            if line.inside is None:
                self.required[index] = RuleLine(line.text, line.cobol, line.line, header)
        self.rule(depth + 1, syntax.increment(loop.counter, loop.by), cobol, header)
        close = syntax.loop_close()
        if close is not None:
            self.emit(depth, close)  # a closing brace: not worth checking


class _BodyWriter(Protocol):
    def __call__(self, depth: int) -> None: ...


@dataclass(frozen=True)
class Loop:
    counter: str  # ident of the VARYING data item
    start: str
    by: str
    test: str  # the UNTIL condition, in the target language


def accept_lines(statement: Simple, layout: Layout) -> list[str]:
    words = statement.words
    if statement.verb != "ACCEPT" or len(words) != 2 or words[1].literal:
        return []
    name = ident(words[1].text)
    return [f"accept_{name}()"] if name in layout.accepted else []


def set_true_lines(statement: Simple, layout: Layout) -> list[str]:
    words = [t.text for t in statement.words]
    if statement.verb != "SET" or words[-2:] != ["TO", "TRUE"] or len(words) < 4:
        return []
    conditions = {c.cobol: c.ident for c in layout.conditions}
    targets = statement.words[1:-2]
    if any(t.literal or t.text not in conditions for t in targets):
        return []
    return [f"set_{conditions[t.text]}()" for t in targets]


def varying(header: tuple[Token, ...], layout: Layout, syntax: Syntax) -> Loop | None:
    """PERFORM [P] VARYING I FROM A BY B UNTIL C, when every part has an exact translation."""
    words = [t.text if not t.literal else "'" for t in header]
    if "VARYING" not in words or "AFTER" in words:
        return None
    at = words.index("VARYING")
    before = words[1:at]
    if len(before) > 1 or (before and header[1].literal):
        return None
    rest = list(header[at + 1 :])
    test_words = [t.text for t in rest]
    if "WITH" in test_words or "TEST" in test_words:
        return None
    try:
        counter_token, from_word, start_token, by_word, by_token, until_word = rest[:6]
    except ValueError:
        return None
    if (from_word.text, by_word.text, until_word.text) != ("FROM", "BY", "UNTIL"):
        return None
    fields = {f.cobol: f for f in layout.fields}
    counter = fields.get(counter_token.text)
    if counter is None or counter_token.literal or counter.kind is not Kind.NUMERIC:
        return None
    start = numeric_operand(start_token, fields, syntax)
    by = numeric_operand(by_token, fields, syntax)
    test = condition(tuple(rest[6:]), layout, syntax)
    if start is None or by is None or test is None:
        return None
    return Loop(counter.ident, start, by, test)


def numeric_operand(token: Token, fields: dict[str, Field], syntax: Syntax) -> str | None:
    if token.literal:
        return None
    if token.text in _ZERO:
        return "0"
    if _NUMBER.match(token.text):
        return syntax.number(token.text)
    item = fields.get(token.text)
    if item is not None and item.kind is Kind.NUMERIC:
        return syntax.variable(item.ident)
    return None


_OPERATORS: dict[tuple[str, ...], str] = {
    (">",): ">", ("<",): "<", ("=",): "=", (">=",): ">=", ("<=",): "<=",
    ("GREATER",): ">", ("GREATER", "THAN"): ">",
    ("LESS",): "<", ("LESS", "THAN"): "<",
    ("EQUAL",): "=", ("EQUAL", "TO"): "=",
    ("GREATER", "THAN", "OR", "EQUAL", "TO"): ">=", ("GREATER", "OR", "EQUAL"): ">=",
    ("LESS", "THAN", "OR", "EQUAL", "TO"): "<=", ("LESS", "OR", "EQUAL"): "<=",
}  # fmt: skip
_NEGATED = {">": "<=", "<": ">=", "=": "!=", ">=": "<", "<=": ">"}


def condition(tokens: tuple[Token, ...], layout: Layout, syntax: Syntax) -> str | None:
    """A simple COBOL condition in the target language, or None when it is not simple.

    Simple means: a condition name (level 88), NOT a condition name, or one
    comparison of two operands, numeric with numeric (any operator) or text
    with text (= and NOT = only, which COBOL pads with spaces).
    """
    words = [t.text for t in tokens]
    conditions = {c.cobol: c.ident for c in layout.conditions}
    if len(tokens) == 1 and not tokens[0].literal and words[0] in conditions:
        return f"{conditions[words[0]]}()"
    if len(tokens) == 2 and words[0] == "NOT" and not tokens[1].literal:
        if words[1] in conditions:
            return syntax.negate(f"{conditions[words[1]]}()")
        return None
    if len(tokens) < 3:
        return None
    left, right = tokens[0], tokens[-1]
    middle = tokens[1:-1]
    if any(t.literal for t in middle):
        return None
    op_words = [t.text for t in middle if t.text != "IS"]
    negated = bool(op_words) and op_words[0] == "NOT"
    if negated:
        op_words = op_words[1:]
    op = _OPERATORS.get(tuple(op_words))
    if op is None:
        return None
    if negated:
        op = _NEGATED[op]
    a = operand(left, layout, syntax)
    b = operand(right, layout, syntax)
    if a is None or b is None:
        return None
    (kind_a, code_a), (kind_b, code_b) = a, b
    if kind_a == "number" and kind_b == "number":
        return syntax.numeric_test(code_a, op, code_b)
    if kind_a == "text" and kind_b == "text" and op in ("=", "!="):
        return syntax.text_test(code_a, code_b, op == "!=")
    return None


def operand(token: Token, layout: Layout, syntax: Syntax) -> tuple[str, str] | None:
    """("number" | "text", code) for an operand rules can compare exactly."""
    if token.literal:
        text = token.text
        quote = text[0]
        inner = text[1:-1]
        if quote in inner.replace(quote * 2, ""):
            return None
        return "text", syntax.string(inner.replace(quote * 2, quote))
    word = token.text
    if _NUMBER.match(word):
        return "number", syntax.number(word)
    if word in _ZERO:
        return "number", "0"
    if word in _SPACE:
        return "text", syntax.string("")
    fields = {f.cobol: f for f in layout.fields}
    item: Field | Group | None = fields.get(word)
    if isinstance(item, Field):
        kind = "number" if item.kind is Kind.NUMERIC else "text"
        return kind, syntax.variable(item.ident)
    groups = {g.cobol: g for g in layout.groups}
    item = groups.get(word)
    if item is not None:
        return "text", f"{item.ident}()"
    return None
