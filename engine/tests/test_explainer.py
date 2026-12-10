from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine.cobol.data_division import read_program, render_type_table
from engine.cobol.procedure import Paragraph, read_paragraphs
from engine.explain.explainer import (
    STATUS_FAILED,
    STATUS_PASSED,
    build_explain_prompt,
    check_explanation,
    explanation_prompt,
    program_words,
    render_markdown,
    render_paragraph_list,
    response_schema,
)

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
SOURCE = (SAMPLES / "03-invoice" / "program.cbl").read_text()
PARAGRAPHS = read_paragraphs(SOURCE)
KNOWN = program_words(SOURCE)

PROGRAM_TEXT = (
    "Reads invoice lines until END, prices each line with a volume discount, "
    "and prints a subtotal, 8.25% tax and a total in WS-GRAND."
)
GOOD_PARAGRAPHS = {
    "MAIN-PARA": "Runs the loop: READ-LINE, then PRICE-LINE for each line, then PRINT-TOTALS.",
    "READ-LINE": "Accepts one record and sets END-OF-INPUT when IN-CODE is END.",
    "PRICE-LINE": "Computes WS-LINE-AMT, a 5 or 10 percent discount, and adds WS-NET.",
    "PRINT-TOTALS": "Prints the subtotal, the tax rounded half away from zero, and total.",
}
GOOD: dict[str, object] = {"program": PROGRAM_TEXT, "paragraphs": GOOD_PARAGRAPHS}


def check(reply: object) -> list[str]:
    text = reply if isinstance(reply, str) else json.dumps(reply)
    return check_explanation(text, PARAGRAPHS, KNOWN).problems


def test_prompt_is_versioned_with_placeholders() -> None:
    prompt = explanation_prompt()
    assert prompt.label == "explain@v1"
    assert prompt.placeholders == {"COBOL_SOURCE", "TYPE_TABLE", "PARAGRAPHS"}


def test_prompt_lists_paragraphs_with_their_calls() -> None:
    text = build_explain_prompt(
        explanation_prompt(),
        cobol_source=SOURCE,
        type_table=render_type_table(read_program(SOURCE)),
        paragraphs=PARAGRAPHS,
    )
    assert "- MAIN-PARA (lines 46-53), PERFORMs READ-LINE, PRICE-LINE, PRINT-TOTALS" in text
    assert "- READ-LINE (lines 55-59), PERFORMs nothing" in text
    assert 'PIC "S9(3) LEADING SEPARATE"' in text
    assert "{{" not in text


def test_paragraph_list_without_paragraphs() -> None:
    assert "no named paragraphs" in render_paragraph_list([])


def test_schema_requires_every_paragraph_and_nothing_else() -> None:
    schema = response_schema(PARAGRAPHS)
    inner = schema["properties"]["paragraphs"]
    assert inner["required"] == ["MAIN-PARA", "READ-LINE", "PRICE-LINE", "PRINT-TOTALS"]
    assert list(inner["properties"]) == inner["required"]
    assert inner["additionalProperties"] is False
    assert schema["required"] == ["program", "paragraphs"]


def test_good_explanation_passes() -> None:
    result = check_explanation(json.dumps(GOOD), PARAGRAPHS, KNOWN)
    assert result.problems == []
    assert result.status == STATUS_PASSED
    assert result.paragraphs["READ-LINE"].startswith("Accepts one record")


def test_fenced_json_and_line_breaks_are_accepted() -> None:
    reply = "```json\n" + json.dumps({**GOOD, "program": PROGRAM_TEXT.replace(", ", ",\n")})
    result = check_explanation(reply + "\n```", PARAGRAPHS, KNOWN)
    assert result.problems == []
    assert "\n" not in result.program


@pytest.mark.parametrize(
    ("reply", "problem"),
    [
        ("Sure! The program reads lines.", "not valid JSON"),
        ("[1, 2]", "not a JSON object"),
        ({"paragraphs": GOOD_PARAGRAPHS}, '"program" is missing'),
        ({**GOOD, "program": "Prints totals."}, '"program" has fewer than 10 words'),
        ({"program": PROGRAM_TEXT}, '"paragraphs" is missing'),
    ],
)
def test_shape_problems(reply: object, problem: str) -> None:
    problems = check(reply)
    assert any(problem in p for p in problems), problems


def test_missing_short_and_invented_paragraphs() -> None:
    paragraphs = dict(GOOD_PARAGRAPHS)
    del paragraphs["PRICE-LINE"]
    paragraphs["READ-LINE"] = "Reads."
    paragraphs["CLOSE-FILES"] = "Closes the input file."
    problems = check({"program": PROGRAM_TEXT, "paragraphs": paragraphs})
    assert "paragraph PRICE-LINE is not explained" in problems
    assert "paragraph READ-LINE: fewer than 3 words: 'Reads.'" in problems
    assert "explains a paragraph that does not exist: CLOSE-FILES" in problems


def test_names_that_are_not_in_the_program_are_reported() -> None:
    reply = {
        **GOOD,
        "program": PROGRAM_TEXT + " Errors go to WS-ERROR-LOG via WRITE-LOG.",
    }
    problems = check(reply)
    assert problems == ["names that are not in the program: WRITE-LOG, WS-ERROR-LOG"]
    result = check_explanation(json.dumps(reply), PARAGRAPHS, KNOWN)
    assert result.status == STATUS_FAILED


def test_reserved_words_and_condition_names_count_as_known() -> None:
    reply = {**GOOD, "program": PROGRAM_TEXT + " END-OF-INPUT ends the PERFORM UNTIL loop."}
    assert check(reply) == []
    assert {"END-OF-INPUT", "WORKING-STORAGE", "END-EVALUATE", "PROGRAM-ID"} <= KNOWN


def test_markdown_report_says_content_is_not_verified() -> None:
    result = check_explanation(json.dumps(GOOD), PARAGRAPHS, KNOWN)
    report = render_markdown(
        sample="03-invoice", explanation=result, paragraphs=PARAGRAPHS, generated_by="m"
    )
    assert "passed the rule checks" in report
    assert "content itself is not verified" in report
    assert "### PRICE-LINE\n\nLines 61-80. PERFORMs: none." in report
    assert "## Problems found" not in report


def test_markdown_report_lists_problems_and_missing_text() -> None:
    result = check_explanation("{}", PARAGRAPHS, KNOWN)
    report = render_markdown(
        sample="x",
        explanation=result,
        paragraphs=[Paragraph("A-PARA", 1, 2, ("B-PARA",))],
        generated_by="m",
    )
    assert "FAILED the rule checks" in report
    assert "## Problems found" in report
    assert "PERFORMs: B-PARA.\n\n(missing)" in report
