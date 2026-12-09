from __future__ import annotations

from engine.verify.diff import SPACE_MARK, diff_outputs


def check(expected: bytes, actual: bytes) -> str | None:
    return diff_outputs(expected, actual, expected_label="COBOL", actual_label="Python")


def test_identical_outputs() -> None:
    assert check(b"A  1\nB\n", b"A  1\nB\n") is None


def test_crlf_is_the_only_thing_forgiven() -> None:
    assert check(b"A\nB\n", b"A\r\nB\r\n") is None


def test_trailing_space_difference_is_reported_visibly() -> None:
    diff = check(b"TOTAL  5\n", b"TOTAL 5\n")
    assert diff is not None
    assert f"-TOTAL{SPACE_MARK}{SPACE_MARK}5" in diff
    assert f"+TOTAL{SPACE_MARK}5" in diff


def test_missing_final_newline_is_a_difference() -> None:
    diff = check(b"A\n", b"A")
    assert diff is not None
    assert "<no newline at end>" in diff
