"""COPY resolution: paste copybooks into the program text before it is read.

Only the plain form is supported: ``COPY name.`` alone on its line (in fixed
format, in the program area). Copybooks may COPY other copybooks. Everything
else that uses COPY (``REPLACING``, ``OF`` / ``IN`` a library, a literal name,
COPY in the middle of other code) fails as an unsupported construct, and a
copybook that cannot be found fails with its name, never silently.

The rest of the engine reads the expanded text. Its line numbers are those of
the expanded text, so :meth:`Expanded.relocate` turns ``line N`` in an error
message back into a line of the program or of a copybook.

GnuCOBOL compiles the original program with ``-I copybooks/`` instead
(:func:`work_files` says which files to put there), so its output stays the
reference for the real program, not for this expansion.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from engine.cobol.datatypes import PictureError, UnsupportedConstructError

MAX_DEPTH = 8  # nested COPY: deeper than this is almost certainly a mistake
COPYBOOK_EXTENSIONS = ("", ".cpy", ".cbl", ".cob")
PROGRAM = ""  # the file name used for lines of the program itself

_WORD = re.compile(r"[A-Z0-9](?:[A-Z0-9-]{0,29}[A-Z0-9])?", re.IGNORECASE)
_COPY_LINE = re.compile(r"^\s*COPY\s+(\S+?)\s*\.\s*$", re.IGNORECASE)
_TOKEN = re.compile(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|[^\s.,;]+")
_LINE_REF = re.compile(r"\bline (\d+)\b")


class CopybookError(PictureError):
    """A copybook is missing or invalid: the program cannot be read as given."""


@dataclass(frozen=True)
class Expanded:
    """The program with every COPY replaced by its copybook."""

    text: str
    origins: tuple[tuple[str, int], ...]  # per expanded line: (copybook name or PROGRAM, line)
    copybooks: dict[str, str] = field(default_factory=dict)  # name used -> source, in use order

    def where(self, line: int) -> str:
        """``line N`` of the program, or ``line N of copybook NAME``."""
        if not 1 <= line <= len(self.origins):
            return f"line {line}"
        name, number = self.origins[line - 1]
        return f"line {number}" if name == PROGRAM else f"line {number} of copybook {name}"

    def relocate(self, message: str) -> str:
        if not self.copybooks:
            return message
        return _LINE_REF.sub(lambda m: self.where(int(m.group(1))), message)

    def sha256(self) -> dict[str, str]:
        """The copybooks used, by name, as SHA-256 of their text: for translation records."""
        return {
            name: hashlib.sha256(source.encode("utf-8")).hexdigest()
            for name, source in self.copybooks.items()
        }


def expand(source: str, library: Mapping[str, str]) -> Expanded:
    """Replace every ``COPY name.`` with the copybook ``name`` from ``library``.

    ``library`` maps copybook names to their text; names are matched without
    regard to case, as GnuCOBOL finds them in a case-insensitive library.
    """
    books = _index(library)
    lines: list[str] = []
    origins: list[tuple[str, int]] = []
    used: dict[str, str] = {}
    _expand_into(source, PROGRAM, books, (), lines, origins, used)
    if not used:
        # No COPY: the text stays byte-identical (line ends included), so prompts
        # and hashes of programs without copybooks do not change.
        return Expanded(source, tuple(origins))
    return Expanded("\n".join(lines) + "\n", tuple(origins), used)


def load_library(directory: Path) -> dict[str, str]:
    """Read the copybooks of a folder (``NAME``, ``NAME.cpy``, ``.cbl`` or ``.cob``)."""
    library: dict[str, str] = {}
    if not directory.is_dir():
        return library
    for path in sorted(directory.iterdir()):
        if not path.is_file() or path.suffix.lower() not in COPYBOOK_EXTENSIONS:
            continue
        name = path.stem if path.suffix else path.name
        check_name(name)
        if name.upper() in (n.upper() for n in library):
            raise CopybookError(f"copybook {name} is in {directory} more than once")
        try:
            library[name] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise CopybookError(f"copybook {path.name} is not UTF-8 text") from exc
    return library


def check_name(name: str) -> str:
    """A copybook name must be a COBOL word (letters, digits, inner hyphens, at most 31)."""
    if not _WORD.fullmatch(name):
        raise CopybookError(f"{name!r} is not a valid copybook name")
    return name


def work_files(expanded: Expanded) -> dict[str, str]:
    """The files GnuCOBOL needs in ``copybooks/``: one per name as the COPY spelled it."""
    return {f"{name}.cpy": source for name, source in expanded.copybooks.items()}


def _index(library: Mapping[str, str]) -> dict[str, tuple[str, str]]:
    books: dict[str, tuple[str, str]] = {}
    for name, source in library.items():
        check_name(name)
        key = name.upper()
        if key in books:
            raise CopybookError(f"copybook {name} is given more than once")
        books[key] = (name, source)
    return books


def _expand_into(
    source: str,
    file: str,
    books: Mapping[str, tuple[str, str]],
    chain: tuple[str, ...],
    lines: list[str],
    origins: list[tuple[str, int]],
    used: dict[str, str],
) -> None:
    free = False
    for number, raw in enumerate(source.splitlines(), start=1):
        directive = raw.strip().upper()
        if directive.startswith(">>SOURCE"):
            free = "FREE" in directive
        name = _copy_target(raw, free, _where(file, number))
        if name is None:
            lines.append(raw)
            origins.append((file, number))
            continue
        key = name.upper()
        if key in chain:
            cycle = " -> ".join((*chain, key))
            raise CopybookError(f"copybooks COPY each other in a loop: {cycle}")
        if len(chain) >= MAX_DEPTH:
            raise CopybookError(
                f"COPY {name} at {_where(file, number)} is nested more than {MAX_DEPTH} deep"
            )
        if key not in books:
            raise CopybookError(f"copybook {name} not found (COPY at {_where(file, number)})")
        canonical, text = books[key]
        used.setdefault(name, text)  # per spelling: GnuCOBOL looks the name up as written
        _expand_into(text, canonical, books, (*chain, key), lines, origins, used)


def _copy_target(raw: str, free: bool, where: str) -> str | None:
    """The copybook name if this line is ``COPY name.``; None when it has no COPY."""
    text = _program_text(raw, free)
    if text is None:
        return None
    words = [t for t in _TOKEN.findall(text) if t[0] not in "'\""]
    if "COPY" not in (w.upper() for w in words):
        return None
    upper = [w.upper() for w in words]
    for word, reason in (
        ("REPLACING", "COPY ... REPLACING is not supported yet"),
        ("OF", "copybook libraries (COPY ... OF) are not supported"),
        ("IN", "copybook libraries (COPY ... IN) are not supported"),
        ("SUPPRESS", "COPY ... SUPPRESS is not supported"),
    ):
        if word in upper[upper.index("COPY") + 1 :]:
            raise UnsupportedConstructError(f"COPY ... {word}", f"{reason}; {where}")
    match = _COPY_LINE.match(text)
    if match is None:
        raise UnsupportedConstructError(
            "COPY in this form", f"only 'COPY name.' alone on one line is supported; {where}"
        )
    name = match.group(1)
    if name[0] in "'\"":
        raise UnsupportedConstructError("COPY with a literal name", where)
    if not _WORD.fullmatch(name):
        raise CopybookError(f"{name!r} is not a valid copybook name ({where})")
    return name


def _program_text(raw: str, free: bool) -> str | None:
    """The part of a line the compiler reads, or None for a comment or a short line."""
    line = raw.expandtabs(8).rstrip()
    if free:
        text = line.strip()
    elif len(line) < 7 or line[6] != " ":
        return None  # comment, debugging or continuation line: data_division judges those
    else:
        text = line[7:72]
    comment = text.find("*>")
    if comment != -1 and "'" not in text[:comment] and '"' not in text[:comment]:
        text = text[:comment]  # a floating comment after the code
    return text if text.strip() else None


def _where(file: str, number: int) -> str:
    return f"line {number}" if file == PROGRAM else f"line {number} of copybook {file}"
