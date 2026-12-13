"""Minimal COBOL reader for Phase 1.

It normalises fixed or free reference format, splits the text into tokens,
rejects constructs that are not supported yet, and reads the DATA DIVISION
into a tree of items whose types come from :mod:`engine.cobol.datatypes`.
It does not parse the PROCEDURE DIVISION; that is left to the translator.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from engine.cobol.datatypes import (
    PictureError,
    PicType,
    SignPosition,
    UnsupportedConstructError,
    normalise_usage,
    parse_pic,
)

_TOKEN = re.compile(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|\S+")

# Reserved words that mean "not supported yet", with the reason.
_UNSUPPORTED_WORDS: dict[str, tuple[str, str]] = {
    "COPY": ("COPY", "copybooks are resolved before this point (engine.cobol.copybooks)"),
    "REPLACE": ("REPLACE", "source text replacement is not built yet"),
    "EXEC": ("EXEC SQL / EXEC CICS", "embedded SQL and CICS are not supported"),
    "RENAMES": ("RENAMES", "level-66 items are not supported yet"),
    "SELECT": ("file I/O (SELECT)", "file handling is not decided yet"),
    "FD": ("file I/O (FD)", "file handling is not decided yet"),
    "SD": ("SORT files (SD)", "sorting is not supported yet"),
    "RD": ("report writer (RD)", "the report writer is not supported"),
    "OPEN": ("file I/O (OPEN)", "file handling is not decided yet"),
    "CLOSE": ("file I/O (CLOSE)", "file handling is not decided yet"),
    "READ": ("file I/O (READ)", "file handling is not decided yet"),
    "WRITE": ("file I/O (WRITE)", "file handling is not decided yet"),
    "REWRITE": ("file I/O (REWRITE)", "file handling is not decided yet"),
    "DELETE": ("file I/O (DELETE)", "file handling is not decided yet"),
    "START": ("file I/O (START)", "file handling is not decided yet"),
    "SORT": ("SORT", "sorting is not supported yet"),
    "MERGE": ("MERGE", "merging is not supported yet"),
    "RELEASE": ("RELEASE", "sorting is not supported yet"),
    "RETURN": ("RETURN", "sorting is not supported yet"),
    "GO": ("GO TO", "unstructured jumps do not map to procedural functions yet"),
    "ALTER": ("ALTER", "self-modifying GO TO is not supported"),
    "CALL": ("CALL", "calling other programs is not supported yet"),
    "CANCEL": ("CANCEL", "calling other programs is not supported yet"),
    "ENTRY": ("ENTRY", "alternative entry points are not supported"),
    "DEPENDING": ("DEPENDING ON", "variable-length tables and GO TO DEPENDING are not supported"),
    "INITIATE": ("report writer (INITIATE)", "the report writer is not supported"),
    "GENERATE": ("report writer (GENERATE)", "the report writer is not supported"),
    "TERMINATE": ("report writer (TERMINATE)", "the report writer is not supported"),
}

_USAGE_WORDS = frozenset(
    {
        "DISPLAY",
        "COMP",
        "COMP-1",
        "COMP-2",
        "COMP-3",
        "COMP-4",
        "COMP-5",
        "COMP-6",
        "COMP-X",
        "COMPUTATIONAL",
        "COMPUTATIONAL-1",
        "COMPUTATIONAL-2",
        "COMPUTATIONAL-3",
        "COMPUTATIONAL-4",
        "COMPUTATIONAL-5",
        "COMPUTATIONAL-X",
        "BINARY",
        "PACKED-DECIMAL",
        "INDEX",
        "POINTER",
        "NATIONAL",
    }
)

_UNSUPPORTED_CLAUSES = frozenset(
    {"JUSTIFIED", "JUST", "BLANK", "SYNCHRONIZED", "SYNC", "EXTERNAL", "GLOBAL", "BASED"}
)
_OCCURS_EXTRAS = frozenset({"ASCENDING", "DESCENDING", "INDEXED", "KEY"})
_CLAUSE_WORDS = (
    frozenset({"PIC", "PICTURE", "USAGE", "VALUE", "VALUES", "SIGN", "LEADING", "TRAILING"})
    | frozenset({"OCCURS", "REDEFINES", "RENAMES"})
    | _USAGE_WORDS
    | _UNSUPPORTED_CLAUSES
)
_DATA_SECTIONS = frozenset({"FILE", "WORKING-STORAGE", "LOCAL-STORAGE", "LINKAGE"})


@dataclass(frozen=True)
class Token:
    text: str  # upper-cased, except literals
    line: int
    literal: bool = False


@dataclass
class DataItem:
    level: int
    name: str
    section: str
    line: int
    pic: PicType | None = None
    occurs: int | None = None
    value: str | None = None
    redefines: str | None = None  # the name of the item whose characters this one shares
    children: list[DataItem] = field(default_factory=list)

    @property
    def is_condition(self) -> bool:
        return self.level == 88

    @property
    def is_group(self) -> bool:
        return self.pic is None and not self.is_condition

    @property
    def size(self) -> int:
        """Size of one occurrence in bytes (DISPLAY usage)."""
        if self.pic is not None:
            return self.pic.size
        return sum(
            child.size * (child.occurs or 1)
            for child in self.storage_children
            if child.redefines is None  # it shares the characters of an earlier child
        )

    @property
    def storage_children(self) -> list[DataItem]:
        return [child for child in self.children if not child.is_condition]

    def walk(self) -> list[DataItem]:
        """This item and every item below it, in source order."""
        return [self, *(item for child in self.children for item in child.walk())]


def normalise_source(source: str) -> list[tuple[int, str]]:
    """Return ``(line number, program text)`` pairs without comments.

    Fixed format: columns 1-6 (sequence) and 73+ (identification) are dropped,
    column 7 is the indicator. ``>>SOURCE FORMAT FREE`` switches to free format.
    """
    lines: list[tuple[int, str]] = []
    free = False
    for number, raw in enumerate(source.splitlines(), start=1):
        line = raw.expandtabs(8).rstrip()
        directive = line.strip().upper()
        if directive.startswith(">>SOURCE"):
            free = "FREE" in directive
            continue
        if free:
            text = line.strip()
            if text and not text.startswith("*>"):
                lines.append((number, text))
            continue
        if len(line) < 7:
            continue
        indicator = line[6]
        if indicator in "*/Dd":  # comment, page eject, debugging line
            continue
        if indicator == "-":
            raise UnsupportedConstructError("continuation line", f"line {number}")
        if indicator != " ":
            raise PictureError(f"line {number}: invalid indicator {indicator!r} in column 7")
        text = line[7:72].rstrip()
        if text.strip():
            lines.append((number, text))
    return lines


def tokenize(lines: list[tuple[int, str]]) -> list[Token]:
    """Split program text into words, literals and sentence-ending periods ('.')."""
    tokens: list[Token] = []
    for number, text in lines:
        for match in _TOKEN.finditer(text):
            word = match.group()
            if word[0] in "'\"":
                tokens.append(Token(word, number, literal=True))
                continue
            word = word.rstrip(",;")
            if word.endswith("."):
                head = word[:-1].rstrip(",;")
                if head:
                    tokens.append(Token(head.upper(), number))
                tokens.append(Token(".", number))
            elif word:
                tokens.append(Token(word.upper(), number))
    return tokens


def check_unsupported(tokens: list[Token]) -> None:
    """Raise :class:`UnsupportedConstructError` for the first unsupported construct."""
    for token in tokens:
        if token.literal:
            continue
        reason = _UNSUPPORTED_WORDS.get(token.text)
        if reason is not None:
            construct, detail = reason
            raise UnsupportedConstructError(construct, f"{detail}; line {token.line}")


def read_program(source: str) -> list[DataItem]:
    """Check a whole program for unsupported constructs and return its data items."""
    tokens = tokenize(normalise_source(source))
    check_unsupported(tokens)
    items = parse_data_division(tokens)
    _check_packed_groups(items, tokens)
    return items


def _check_packed_groups(items: list[DataItem], tokens: list[Token]) -> None:
    """COMP-3 is supported for values only: a group that holds a COMP-3 field may not
    be used in the PROCEDURE DIVISION (DISPLAY, MOVE, ACCEPT, compare), because
    that would show or copy its packed bytes, which records as text do not model."""
    packed: dict[str, str] = {}  # group name -> one COMP-3 field in it
    for root in items:
        for group in root.walk():
            if not group.is_group:
                continue
            inner = next((i for i in group.walk() if i.pic is not None and i.pic.packed), None)
            if inner is not None and group.name != "FILLER":
                packed[group.name] = inner.name
    start = find_division(tokens, "PROCEDURE")
    if not packed or start is None:
        return
    for token in tokens[start + 3 :]:
        if not token.literal and token.text in packed:
            raise UnsupportedConstructError(
                "a group that holds COMP-3 used as a whole",
                f"{token.text} holds {packed[token.text]}; DISPLAY, MOVE or ACCEPT of it would"
                f" use packed bytes; line {token.line}",
            )


def parse_data_division(tokens: list[Token]) -> list[DataItem]:
    """Read the DATA DIVISION into a list of level-01 and level-77 items."""
    start = find_division(tokens, "DATA")
    end = find_division(tokens, "PROCEDURE")
    if start is None:
        return []
    body = tokens[start + 3 : end if end is not None else len(tokens)]

    roots: list[DataItem] = []
    stack: list[DataItem] = []
    section = ""
    for sentence in _sentences(body):
        first = sentence[0]
        if len(sentence) == 2 and sentence[1].text == "SECTION":
            if first.text not in _DATA_SECTIONS:
                raise UnsupportedConstructError(f"{first.text} SECTION", f"line {first.line}")
            section = first.text
            stack = []
            continue
        if not first.text.isdigit():
            raise PictureError(f"line {first.line}: expected a level number, got {first.text!r}")
        item = _parse_entry(sentence, section)
        _attach(item, roots, stack)
    _check_redefines(roots)
    for root in roots:
        for item in root.walk():
            _check_redefines(item.storage_children)
    return roots


def find_division(tokens: list[Token], name: str) -> int | None:
    for index in range(len(tokens) - 2):
        if (
            tokens[index].text == name
            and tokens[index + 1].text == "DIVISION"
            and tokens[index + 2].text == "."
        ):
            return index
    return None


def _sentences(tokens: list[Token]) -> list[list[Token]]:
    sentences: list[list[Token]] = []
    current: list[Token] = []
    for token in tokens:
        if token.text == "." and not token.literal:
            if current:
                sentences.append(current)
            current = []
        else:
            current.append(token)
    if current:
        raise PictureError(f"line {current[0].line}: data description does not end with '.'")
    return sentences


def _parse_entry(words: list[Token], section: str) -> DataItem:
    level_token = words[0]
    level = int(level_token.text)
    if not (1 <= level <= 49 or level in (77, 88)):
        raise PictureError(f"line {level_token.line}: invalid level number {level}")

    index = 1
    name = "FILLER"
    if index < len(words) and not words[index].literal and words[index].text not in _CLAUSE_WORDS:
        name = words[index].text
        index += 1

    picture: str | None = None
    usage = "DISPLAY"
    sign: SignPosition | None = None
    occurs: int | None = None
    value: str | None = None
    redefines: str | None = None

    def take(position: int) -> Token:
        if position >= len(words):
            raise PictureError(f"line {level_token.line}: incomplete data description for {name}")
        return words[position]

    def skip(position: int, *optional: str) -> int:
        while position < len(words) and words[position].text in optional:
            position += 1
        return position

    while index < len(words):
        word = words[index].text
        if words[index].literal:
            raise PictureError(f"line {words[index].line}: unexpected literal in {name}")
        if word in ("PIC", "PICTURE"):
            index = skip(index + 1, "IS")
            picture = take(index).text
            index += 1
        elif word == "USAGE":
            index = skip(index + 1, "IS")
            usage = take(index).text
            index += 1
        elif word in _USAGE_WORDS:
            usage = word
            index += 1
        elif word in ("VALUE", "VALUES"):
            index = skip(index + 1, "IS", "ARE")
            parts: list[str] = []
            while index < len(words) and (
                words[index].literal or words[index].text not in _CLAUSE_WORDS
            ):
                parts.append(words[index].text)
                index += 1
            if not parts:
                raise PictureError(f"line {level_token.line}: VALUE without a literal in {name}")
            value = " ".join(parts)
        elif word in ("SIGN", "LEADING", "TRAILING"):
            if word == "SIGN":
                index = skip(index + 1, "IS")
            position = take(index).text
            if position not in ("LEADING", "TRAILING"):
                raise PictureError(f"line {level_token.line}: expected LEADING or TRAILING")
            index += 1
            separate = index < len(words) and words[index].text == "SEPARATE"
            if separate:
                index = skip(index + 1, "CHARACTER")
            sign = {
                ("LEADING", False): SignPosition.LEADING,
                ("LEADING", True): SignPosition.LEADING_SEPARATE,
                ("TRAILING", False): SignPosition.TRAILING,
                ("TRAILING", True): SignPosition.TRAILING_SEPARATE,
            }[(position, separate)]
        elif word == "REDEFINES":
            if index != 2:  # level, then a data name (FILLER written out), then REDEFINES
                raise PictureError(
                    f"line {level_token.line}: REDEFINES must come right after the data name"
                )
            target = take(index + 1)
            if target.literal or target.text in _CLAUSE_WORDS:
                raise PictureError(f"line {level_token.line}: REDEFINES needs a data name")
            redefines = target.text
            index += 2
        elif word == "OCCURS":
            count = take(index + 1).text
            if not count.isdigit():
                raise PictureError(f"line {level_token.line}: OCCURS needs a number in {name}")
            occurs = int(count)
            index = skip(index + 2, "TIMES")
            if index < len(words) and words[index].text in _OCCURS_EXTRAS:
                raise UnsupportedConstructError(
                    f"OCCURS ... {words[index].text}", f"line {words[index].line}"
                )
        elif word in _UNSUPPORTED_CLAUSES:
            raise UnsupportedConstructError(f"{word} clause", f"line {words[index].line}")
        else:
            raise PictureError(
                f"line {words[index].line}: unexpected word {word!r} in data description of {name}"
            )

    item = DataItem(
        level, name, section, level_token.line, occurs=occurs, value=value, redefines=redefines
    )
    if level == 88:
        if redefines is not None:
            raise PictureError(f"line {level_token.line}: a level-88 item cannot REDEFINE")
        if value is None:
            raise PictureError(f"line {level_token.line}: level-88 item {name} needs a VALUE")
        return item
    if picture is not None:
        try:
            item.pic = parse_pic(picture, usage=usage, sign=sign)
        except UnsupportedConstructError as exc:
            raise UnsupportedConstructError(
                exc.construct, f"{exc.detail + '; ' if exc.detail else ''}line {level_token.line}"
            ) from exc
        except PictureError as exc:
            raise PictureError(f"line {level_token.line}: {exc}") from exc
    elif normalise_usage(usage) != "DISPLAY":
        raise UnsupportedConstructError(
            f"USAGE {normalise_usage(usage)}", f"line {level_token.line}"
        )
    elif level == 77:
        raise PictureError(f"line {level_token.line}: level-77 item {name} needs a PICTURE")
    elif sign is not None:
        raise UnsupportedConstructError("SIGN clause on a group item", f"line {level_token.line}")
    return item


def _attach(item: DataItem, roots: list[DataItem], stack: list[DataItem]) -> None:
    if item.level in (1, 77):
        roots.append(item)
        stack[:] = [item]
        return
    if not stack:
        raise PictureError(f"line {item.line}: level {item.level:02d} item outside a record")
    if item.is_condition:
        stack[-1].children.append(item)
        return
    while stack and stack[-1].level >= item.level:
        stack.pop()
    if not stack or stack[-1].level == 77:
        raise PictureError(f"line {item.line}: level {item.level:02d} item has no parent group")
    parent = stack[-1]
    if parent.pic is not None:
        raise PictureError(
            f"line {item.line}: {parent.name} has a PICTURE, so it cannot contain {item.name}"
        )
    parent.children.append(item)
    stack.append(item)


def _check_redefines(siblings: list[DataItem]) -> None:
    """REDEFINES as the rules support it, among items at the same level of one parent.

    The item must REDEFINE the item right before it (or the one an earlier
    REDEFINES of it names), in the same section; it may not be larger, hold a
    VALUE (its characters come from the first definition) or use OCCURS.
    """
    previous: DataItem | None = None
    for item in siblings:
        target = item.redefines
        if target is not None:
            where = f"{item.name}, line {item.line}"
            if previous is None or target not in (previous.name, previous.redefines):
                raise PictureError(
                    f"line {item.line}: {item.name} REDEFINES {target}, which is not the item"
                    " right before it at the same level"
                )
            original = next(s for s in siblings if s.name == target and s.redefines is None)
            if original.section != item.section:
                raise PictureError(f"line {item.line}: REDEFINES across sections")
            if item.size > original.size:
                raise UnsupportedConstructError(
                    "REDEFINES larger than the item it redefines",
                    f"{where}: {item.size} chars over {original.size}",
                )
            for inner in (*item.walk(), *original.walk()):
                if inner.pic is not None and inner.pic.packed:
                    raise UnsupportedConstructError(
                        "REDEFINES over a COMP-3 item",
                        f"{where}: {inner.name} is packed, and only its value is modelled",
                    )
            for inner in item.walk():
                if inner.occurs is not None or original.occurs is not None:
                    raise UnsupportedConstructError("REDEFINES with OCCURS", where)
                if inner.value is not None and not inner.is_condition:
                    raise UnsupportedConstructError(
                        "VALUE in a REDEFINES item",
                        f"{inner.name}, line {inner.line}: its characters come from {target}",
                    )
        previous = item


def render_type_table(items: list[DataItem]) -> str:
    """Describe every data item, its position in its record and its fixed type."""
    lines: list[str] = []
    section = None
    for root in items:
        if root.section != section:
            section = root.section
            lines.append(f"{section} SECTION")
        _render_item(root, 1, 0, lines)
    return "\n".join(lines)


def _render_item(item: DataItem, start: int, depth: int, lines: list[str]) -> None:
    indent = "  " * (depth + 1)
    if item.is_condition:
        lines.append(f"{indent}88 {item.name}: condition, true when the parent = {item.value}")
        return
    end = start + item.size - 1
    head = f"{indent}{item.level:02d} {item.name} [chars {start}-{end}]"
    if item.occurs:
        head += f" OCCURS {item.occurs} (a list of {item.occurs}, each {item.size} chars)"
    if item.pic is not None:
        head += f' PIC "{item.pic.runtime_spec}": {item.pic.describe()}'
    else:
        head += f": group of {item.size} chars, displayed as its children joined"
    if item.redefines is not None:
        head += (
            f"; REDEFINES {item.redefines}: the same characters as {item.redefines},"
            " read another way (a change through one name changes the other)"
        )
    elif item.value is not None:
        head += f"; initial VALUE {item.value}"
    elif item.pic is not None:
        head += "; no VALUE"
    lines.append(head)
    offset = start
    starts: dict[str, int] = {}
    for child in item.children:
        if child.redefines is not None:
            _render_item(child, starts[child.redefines], depth + 1, lines)
            continue
        starts[child.name] = offset
        _render_item(child, offset, depth + 1, lines)
        if not child.is_condition:
            offset += child.size * (child.occurs or 1)
