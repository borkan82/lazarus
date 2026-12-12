"""Rule checks on the model's answer for one hole of a plan, before it goes in.

An answer must be one expression in the target language that uses exactly the
data items of the COBOL expression (each one, no others), every numeric literal
of it with the same value, no float and, in PHP, no arithmetic operator on
numbers. A condition may also call same(), and the groups and level-88
conditions the COBOL condition names.

The checks are deliberately strict: an answer that fails one is never run, and
goes back to the model with the message.
"""

from __future__ import annotations

import ast
import re
from decimal import Decimal, InvalidOperation

from engine.translate.body_checks import blank_literals
from engine.translate.planner import Hole

_PHP_ARITHMETIC = re.compile(r"[\w)\]'\"]\s*(?P<op>[+*/%]|-(?!>))(?![+\-=])")
_PHP_FLOAT = re.compile(r"(?<![\w.$'])\d+\.\d+(?:[eE][+-]?\d+)?(?![\w.'])")
_PHP_CALL = re.compile(r"(?<![\w$>])(?P<name>[A-Za-z_]\w*)\s*\(")
_PHP_VARIABLE = re.compile(r"\$(?P<name>[A-Za-z_]\w*)")
_PHP_NUMBER = re.compile(r"'(?P<q>[+-]?\d+(?:\.\d+)?)'|(?<![\w.$'])(?P<b>\d+(?:\.\d+)?)(?![\w.'])")
_PHP_KEYWORDS = frozenset({"true", "false"})
_PHP_ARITHMETIC_CALLS = frozenset({"add", "sub", "mul", "div"})


def answer_from(reply_code: str, hole: Hole) -> str:
    """The expression alone. A reply that repeats the whole line is cut back to the
    part that replaces the placeholder; a trailing ';' is dropped."""
    lines = [line.strip() for line in reply_code.strip().splitlines() if line.strip()]
    text = " ".join(lines)
    before, _, after = hole.line.partition(hole.placeholder)
    if before and text.startswith(before) and text.endswith(after) and len(text) > len(before):
        text = text[len(before) : len(text) - len(after)] if after else text[len(before) :]
    return text.strip().rstrip(";").strip()


def _decimal(text: str) -> Decimal | None:
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _literal_problems(hole: Hole, found: list[Decimal]) -> list[str]:
    problems = []
    remaining = list(found)
    for literal in hole.literals:
        value = _decimal(literal)
        if value is not None and value in remaining:
            remaining.remove(value)
        else:
            problems.append(f"the number {literal} of the COBOL {hole.kind} is missing")
    return problems


def _name_problems(hole: Hole, used: set[str], prefix: str) -> list[str]:
    allowed = set(hole.names)
    problems = [
        f"{prefix}{name} is not in the COBOL {hole.kind}; use only"
        f" {', '.join(prefix + n for n in hole.names) or 'its numbers'}"
        for name in sorted(used - allowed)
    ]
    problems += [
        f"{prefix}{name} ({_cobol_name(name)}) is in the COBOL {hole.kind} but not in yours"
        for name in hole.names
        if name not in used
    ]
    return problems


def _cobol_name(name: str) -> str:
    return name.upper().replace("_", "-")


def python_answer_problems(answer: str, hole: Hole) -> str | None:
    """Why ``answer`` cannot fill ``hole`` in Python, or None."""
    if not answer:
        return "the reply has no expression"
    try:
        tree = ast.parse(answer, mode="eval")
    except SyntaxError:
        return f"`{answer}` is not one Python expression"
    calls = {"Decimal", *(("same", *hole.calls) if hole.kind == "condition" else ())}
    used: set[str] = set()
    numbers: list[Decimal] = []
    problems: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in calls:
                text = ast.unparse(node.func)
                problems.append(
                    f"{text}() cannot be called here; allowed: {', '.join(sorted(calls))}"
                )
            elif node.func.id == "Decimal":
                arg = node.args[0] if len(node.args) == 1 else None
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    value = _decimal(arg.value)
                    if value is not None:
                        numbers.append(value)
                        continue
                problems.append('write a decimal constant as Decimal("0.05"), with a string')
        elif isinstance(node, ast.Name):
            if node.id not in calls:
                used.add(node.id)
        elif isinstance(node, ast.Constant):
            if isinstance(node.value, float):
                problems.append(f'{node.value} is a float: write Decimal("{node.value}")')
            elif isinstance(node.value, int) and not isinstance(node.value, bool):
                numbers.append(Decimal(node.value))
        elif isinstance(node, ast.Attribute | ast.Lambda | ast.Subscript | ast.NamedExpr):
            problems.append(f"`{ast.unparse(node)}` is not allowed in the expression")
    problems += _name_problems(hole, used, "")
    problems += _literal_problems(hole, numbers)
    if hole.kind == "expression" and isinstance(tree.body, ast.Compare | ast.BoolOp):
        problems.append("an arithmetic expression is wanted, not a comparison")
    return "; ".join(dict.fromkeys(problems)) or None


def php_answer_problems(answer: str, hole: Hole) -> str | None:
    """Why ``answer`` cannot fill ``hole`` in PHP, or None."""
    if not answer:
        return "the reply has no expression"
    if answer.count("(") != answer.count(")"):
        return f"the parentheses in `{answer}` do not match"
    code = blank_literals(answer, hash_comments=True, slash_comments=True)
    problems: list[str] = []
    for m in _PHP_FLOAT.finditer(code):
        problems.append(f"{m.group(0)} is a float: write it as a string, '{m.group(0)}'")
    for m in _PHP_ARITHMETIC.finditer(code):
        problems.append(
            f"{m.group('op')} on numbers. Numbers are strings: use add(), sub(), mul(), div()"
        )
    allowed_calls = set(_PHP_ARITHMETIC_CALLS)
    if hole.kind == "condition":
        allowed_calls |= {"cmp", "same", *hole.calls}
    for m in _PHP_CALL.finditer(code):
        name = m.group("name")
        if name not in allowed_calls and name not in _PHP_KEYWORDS:
            problems.append(
                f"{name}() cannot be called here; allowed: {', '.join(sorted(allowed_calls))}"
            )
    for name in ("sub", "div"):
        for m in re.finditer(rf"(?<![\w$>]){name}\s*\(", code):
            if _argument_count(code, m.end() - 1) != 2:
                problems.append(f"{name}() takes exactly two arguments; nest calls for more")
    used = {m.group("name") for m in _PHP_VARIABLE.finditer(code)}
    problems += _name_problems(hole, used, "$")
    numbers = []
    for m in _PHP_NUMBER.finditer(answer):
        value = _decimal(m.group("q") or m.group("b"))
        if value is not None:
            numbers.append(value)
    problems += _literal_problems(hole, numbers)
    return "; ".join(dict.fromkeys(problems)) or None


def _argument_count(code: str, open_paren: int) -> int:
    depth, count, seen = 0, 0, False
    for c in code[open_paren:]:
        if c in "([":
            depth += 1
            if depth == 1:
                continue
        elif c in ")]":
            depth -= 1
            if depth == 0:
                return count + (1 if seen else 0)
        if depth == 1 and c == ",":
            count += 1
            seen = False
        elif depth >= 1 and not c.isspace():
            seen = True
    return count
