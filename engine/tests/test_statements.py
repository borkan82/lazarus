from __future__ import annotations

from pathlib import Path

import pytest

from engine.cobol.data_division import normalise_source, tokenize
from engine.cobol.procedure import read_paragraphs
from engine.cobol.statements import (
    Block,
    NotStructuredError,
    Simple,
    Statement,
    paragraph_tokens,
    split_statements,
    words_of,
)
from engine.pipeline import sample_text

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


def split(body: str, paragraphs: frozenset[str] = frozenset({"P", "Q"})) -> tuple[Statement, ...]:
    lines = [(n, text) for n, text in enumerate(body.splitlines(), start=1)]
    return split_statements(tokenize(lines), paragraphs)


def shape(statements: tuple[Statement, ...]) -> list[object]:
    """A readable picture of the tree: text for a statement, nested lists for blocks."""
    out: list[object] = []
    for s in statements:
        if isinstance(s, Simple):
            out.append(words_of(s.words))
        else:
            out.append(
                [words_of(s.header), *[[words_of(b.header), shape(b.body)] for b in s.branches]]
            )
    return out


def test_simple_statements_end_at_the_next_verb() -> None:
    assert shape(split("MOVE A TO B ADD 1 TO C\n DISPLAY 'X' B STOP RUN.")) == [
        "MOVE A TO B",
        "ADD 1 TO C",
        "DISPLAY 'X' B",
        "STOP RUN",
    ]


def test_if_else_and_nesting() -> None:
    tree = shape(split("IF A > 1 THEN IF B = 'Y' MOVE 1 TO C END-IF ELSE MOVE 2 TO C END-IF."))
    assert tree == [
        [
            "IF A > 1",
            ["", [["IF B = 'Y'", ["", ["MOVE 1 TO C"]]]]],
            ["ELSE", ["MOVE 2 TO C"]],
        ]
    ]


def test_a_period_closes_every_open_if() -> None:
    tree = shape(split("IF A = 1 MOVE 1 TO B. MOVE 2 TO C."))
    assert tree == [["IF A = 1", ["", ["MOVE 1 TO B"]]], "MOVE 2 TO C"]


def test_evaluate_with_when_other() -> None:
    tree = shape(split("EVALUATE X WHEN 'R' ADD 1 TO R WHEN OTHER MOVE 0 TO R END-EVALUATE."))
    assert tree == [["EVALUATE X", ["WHEN 'R'", ["ADD 1 TO R"]], ["WHEN OTHER", ["MOVE 0 TO R"]]]]


def test_inline_and_out_of_line_perform() -> None:
    tree = shape(split("PERFORM P PERFORM UNTIL A = 1 PERFORM Q END-PERFORM PERFORM P UNTIL B."))
    assert tree == [
        "PERFORM P",
        ["PERFORM UNTIL A = 1", ["", ["PERFORM Q"]]],
        "PERFORM P UNTIL B",
    ]


def test_varying_header_keeps_its_phrase() -> None:
    (loop,) = split("PERFORM VARYING I FROM 1 BY 1 UNTIL I > N DISPLAY I END-PERFORM.")
    assert isinstance(loop, Block)
    assert words_of(loop.header) == "PERFORM VARYING I FROM 1 BY 1 UNTIL I > N"
    assert shape(loop.branches[0].body) == ["DISPLAY I"]


@pytest.mark.parametrize(
    "body",
    [
        "ADD 1 TO A ON SIZE ERROR DISPLAY 'X'.",
        "ADD 1 TO A END-ADD.",
        "IF A = 1 NEXT SENTENCE END-IF.",
        "INSPECT A TALLYING B FOR ALL 'X'.",
        "PERFORM UNTIL A = 1 DISPLAY A.",
    ],
)
def test_what_the_splitter_does_not_know_is_refused(body: str) -> None:
    with pytest.raises(NotStructuredError):
        split(body)


def test_a_data_name_starting_with_end_is_just_a_name() -> None:
    assert shape(split("SET END-OF-INPUT TO TRUE.")) == ["SET END-OF-INPUT TO TRUE"]


@pytest.mark.parametrize("sample", sorted(p.name for p in SAMPLES.iterdir() if p.is_dir()))
def test_every_sample_paragraph_is_structured(sample: str) -> None:
    source = sample_text(SAMPLES / sample)
    paragraphs = read_paragraphs(source)
    names = frozenset(p.name for p in paragraphs)
    for paragraph in paragraphs:
        tokens = paragraph_tokens(source, paragraph)
        assert tokens and tokens[-1].text == "."
        assert split_statements(tokens, names)


def test_paragraph_tokens_are_only_that_body() -> None:
    source = (SAMPLES / "01-payroll" / "program.cbl").read_text()
    read = next(p for p in read_paragraphs(source) if p.name == "READ-EMPLOYEE")
    tokens = paragraph_tokens(source, read)
    assert [t.text for t in tokens[:2]] == ["ACCEPT", "WS-IN-REC"]
    assert all(read.line < t.line <= read.end_line for t in tokens)
    assert normalise_source(source)  # the source itself is fixed format
