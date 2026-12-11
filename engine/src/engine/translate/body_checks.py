"""Rule checks on a model-written paragraph body, before anything runs.

Each check finds a mistake that would crash the program or silently give wrong
output, and says what to write instead. The checks only report: they never
change the code. A body that fails one is not run and goes back to the model
with the message, like a body that still has COBOL in it.

String literals and comments are blanked first, so text such as 'TOTAL + TAX'
or a comment never triggers a check. Line numbers count lines of the body.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from engine.translate.skeleton import Kind, Layout, ident


@dataclass(frozen=True)
class _Names:
    """The skeleton's names, sorted by how a body may use them."""

    variables: frozenset[str]  # data items: read as variables
    no_args: dict[str, str]  # function -> hint, for functions called with no argument
    one_value: frozenset[str]  # set_ functions of data items and groups: need a value
    groups: frozenset[str]  # group functions (also in no_args)
    numbers: frozenset[str]  # numeric data items (not edited ones, which are text)


def _names(layout: Layout) -> _Names:
    no_args: dict[str, str] = {"stop_run": "STOP RUN is stop_run()", "run": ""}
    for p in layout.paragraphs:
        no_args[ident(p.name)] = f"PERFORM {p.name} is {ident(p.name)}()"
    for g in layout.groups:
        no_args[g.ident] = f"{g.ident}() gives the characters of {g.cobol}"
    for c in layout.conditions:
        no_args[c.ident] = f"IF {c.cobol} is {c.ident}()"
        no_args[f"set_{c.ident}"] = f"SET {c.cobol} TO TRUE is set_{c.ident}()"
    for name in layout.accepted:
        no_args[f"accept_{name}"] = f"accept_{name}() reads the next input line itself"
    for f in layout.fields:
        if f.kind is Kind.NUMERIC:
            no_args[f"show_{f.ident}"] = f"show_{f.ident}() formats {f.cobol} for DISPLAY"
    return _Names(
        variables=frozenset(f.ident for f in layout.fields),
        no_args=no_args,
        one_value=frozenset(
            [f"set_{f.ident}" for f in layout.fields] + [f"set_{g.ident}" for g in layout.groups]
        ),
        groups=frozenset(g.ident for g in layout.groups),
        numbers=frozenset(f.ident for f in layout.fields if f.kind is Kind.NUMERIC),
    )


def blank_literals(code: str, *, hash_comments: bool, slash_comments: bool) -> str:
    """``code`` with every string literal emptied ('' or "") and comments removed.

    Newlines are kept, so positions still map to the same line numbers.
    """
    out: list[str] = []
    i, n = 0, len(code)
    while i < n:
        c = code[i]
        if c in "'\"":
            j = i + 1
            while j < n and code[j] != c and code[j] != "\n":
                j += 2 if code[j] == "\\" else 1
            out.append(c + c)
            i = j + 1 if j < n and code[j] == c else j
        elif (hash_comments and c == "#") or (slash_comments and code.startswith("//", i)):
            j = code.find("\n", i)
            i = n if j < 0 else j
        elif slash_comments and code.startswith("/*", i):
            j = code.find("*/", i + 2)
            end = n if j < 0 else j + 2
            out.append("\n" * code.count("\n", i, end))
            i = end
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _line(code: str, position: int) -> int:
    return code.count("\n", 0, position) + 1


def _call_problems(code: str, names: _Names, before: str) -> list[tuple[int, str]]:
    """Arguments given to a function that takes none, or missing from a set_ function.

    ``before`` is a character class of what may not precede the name (so set_x
    is not read as x, and PHP $x( is not a call of x).
    """
    found: list[tuple[int, str]] = []
    for name, hint in names.no_args.items():
        for m in re.finditer(rf"(?<![{before}]){re.escape(name)}\s*\(\s*(?!\))", code):
            text = f"{name}() takes no argument"
            found.append((_line(code, m.start()), f"{text}: {hint}" if hint else text))
    for name in sorted(names.one_value):
        for m in re.finditer(rf"(?<![{before}]){re.escape(name)}\s*\(\s*\)", code):
            found.append((_line(code, m.start()), f"{name}() needs the value to store"))
    return found


def _arguments(code: str, open_paren: int) -> list[str]:
    """The top-level arguments of the call whose ``(`` is at ``open_paren``."""
    args: list[str] = []
    depth, start = 0, open_paren + 1
    for i in range(open_paren, len(code)):
        c = code[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                args.append(code[start:i].strip())
                break
        elif c == "," and depth == 1:
            args.append(code[start:i].strip())
            start = i + 1
    return [a for a in args if a]


_NUMBER_ARGUMENT = re.compile(r"^(?:[+-]?\d+(?:\.\d+)?|Decimal\s*\(.*\))$", re.DOTALL)


def _same_on_numbers(code: str, names: _Names, prefix: str, how: str) -> list[tuple[int, str]]:
    """same() pads and compares text; numbers (e.g. 0 and 0.0000) need a numeric test.

    ``prefix`` is how a variable is written ('' or '$'); ``how`` says what to use.
    """
    found: list[tuple[int, str]] = []
    for m in re.finditer(r"(?<![\w$>])same\s*\(", code):
        for arg in _arguments(code, m.end() - 1):
            name = arg[len(prefix) :] if prefix and arg.startswith(prefix) else arg
            if (name in names.numbers and arg == prefix + name) or _NUMBER_ARGUMENT.match(arg):
                found.append(
                    (
                        _line(code, m.start()),
                        f"same() compares text, but {arg} is a number: {how}",
                    )
                )
                break
    return found


MAX_QUOTED_LINE = 80


def _report(found: list[tuple[int, str]], body: str) -> str | None:
    """One message per body line, quoting the line so the model fixes that one.

    ``found`` holds (line number, problem); the line text comes from ``body``
    as the model wrote it, not from the copy with literals blanked.
    """
    if not found:
        return None
    lines = body.splitlines()
    problems: dict[int, list[str]] = {}
    for number, text in sorted(found):
        if text not in problems.setdefault(number, []):
            problems[number].append(text)
    messages = []
    for number, texts in problems.items():
        quoted = lines[number - 1].strip() if number <= len(lines) else ""
        if len(quoted) > MAX_QUOTED_LINE:
            quoted = quoted[: MAX_QUOTED_LINE - 1].rstrip() + "…"
        where = f"line {number} of the body"
        if quoted:
            where += f" (`{quoted}`)"
        messages.append(f"{where}: {'; '.join(texts)}")
    return "; ".join(messages)


def python_problems(body: str, layout: Layout) -> str | None:
    """Mistakes in a Python paragraph body, or None."""
    names = _names(layout)
    code = blank_literals(body, hash_comments=True, slash_comments=False)
    found = _call_problems(code, names, r"\w.")
    found += _same_on_numbers(
        code, names, "", "compare numbers with == < > <= >=, e.g. if ws_rate == 0:"
    )
    for name in names.no_args:
        for m in re.finditer(rf"(?<![\w.]){re.escape(name)}\b(?!\s*\()", code):
            what = "group" if name in names.groups else "function"
            found.append(
                (
                    _line(code, m.start()),
                    f"{name} is a {what}, not a variable: call it, {name}()",
                )
            )
    for name in sorted(names.variables):
        pattern = rf"^[ \t]*{re.escape(name)}\s*([+\-*/]?=)(?!=)"
        for m in re.finditer(pattern, code, re.MULTILINE):
            found.append(
                (
                    _line(code, m.start()),
                    f"never assign to {name} with {m.group(1)}; change it only with"
                    f" set_{name}(...), which stores the value the way COBOL does",
                )
            )
        for m in re.finditer(rf"(?<![\w.]){re.escape(name)}\s*:=", code):
            found.append(
                (
                    _line(code, m.start()),
                    f"never assign to {name} with :=; change it only with"
                    f" set_{name}(...), which stores the value the way COBOL does",
                )
            )
    # A for loop (or comprehension) sets its variable without the setter, so the
    # value is not stored the way COBOL does (PIC digits, wrap-around).
    for m in re.finditer(r"(?<![\w.])for[ \t]+(?P<targets>[\w \t,()\[\]]+?)[ \t]+in\b", code):
        for target in re.split(r"[\s,()\[\]]+", m.group("targets")):
            if target in names.variables:
                found.append(
                    (
                        _line(code, m.start()),
                        f"never use {target} as a for loop variable: a for loop sets it"
                        f" without set_{target}(...). PERFORM VARYING is set_{target}(start),"
                        f" then a while loop with the same test that ends with"
                        f" set_{target}(...)",
                    )
                )
    return _report(found, body)


# A binary arithmetic operator: after an operand (name, closing bracket or quote).
_PHP_ARITHMETIC = re.compile(r"[\w)\]'\"]\s*(?P<op>[+*/%]|-(?!>))(?![+\-=])")
# A number with a decimal point outside quotes (string literals are blanked first).
_PHP_FLOAT = re.compile(r"(?<![\w.$])\d+\.\d+(?:[eE][+-]?\d+)?(?![\w.])")
_PHP_VARIABLE = re.compile(r"\$(?P<name>[A-Za-z_]\w*)")
_PHP_LOCAL = re.compile(
    r"\$(?P<a>\w+)\s*(?:[+\-*/.]?=)(?![=>])|\bas\s+\$(?P<b>\w+)|\$(?P<c>\w+)\s*=>"
)


def php_problems(body: str, layout: Layout) -> str | None:
    """Mistakes in a PHP paragraph body, or None."""
    names = _names(layout)
    code = blank_literals(body, hash_comments=True, slash_comments=True)
    found = _call_problems(code, names, r"\w$>")
    found += _same_on_numbers(
        code, names, "$", "compare numbers with cmp(), e.g. cmp($ws_rate, 0) === 0"
    )
    for m in _PHP_FLOAT.finditer(code):
        literal = m.group(0)
        found.append(
            (
                _line(code, m.start()),
                f"{literal} is a float. Write a decimal constant as a string, '{literal}';"
                " floats are never used for numbers",
            )
        )
    for m in _PHP_ARITHMETIC.finditer(code):
        found.append(
            (
                _line(code, m.start("op")),
                f"{m.group('op')} on numbers. Numbers are strings: use add(), sub(), mul(),"
                " div() for every operation, e.g. add(mul($a, $b), mul($c, $d))",
            )
        )
    locals_ = {
        next(g for g in (m.group("a"), m.group("b"), m.group("c")) if g)
        for m in _PHP_LOCAL.finditer(code)
    }
    for m in _PHP_VARIABLE.finditer(code):
        name = m.group("name")
        where = _line(code, m.start())
        if name in names.variables:
            continue
        stem = name.lstrip("_")
        if stem in names.groups:
            found.append((where, f"${name} is not a variable: call the group, {stem}()"))
        elif name in names.no_args:
            found.append((where, f"${name} is not a variable: call it, {name}()"))
        elif name not in locals_:
            found.append(
                (where, f"${name} is not defined: use only the data items in the list above")
            )
    for name in sorted(names.variables):
        pattern = rf"\${re.escape(name)}\s*(?P<op>[+\-*/.]?=)(?![=>])"
        for m in re.finditer(pattern, code):
            found.append(
                (
                    _line(code, m.start()),
                    f"never assign to ${name} with {m.group('op')}; change it only with"
                    f" set_{name}(...), which stores the value the way COBOL does",
                )
            )
    return _report(found, body)
