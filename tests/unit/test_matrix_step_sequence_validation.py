from __future__ import annotations

from backend.modules.test_plan.matrix_step_sequence_validation import (
    parse_step_tokens,
    validate_group_step_sequences,
)


def test_parse_step_tokens_extracts_sequence_and_suffix() -> None:
    parsed, warnings = parse_step_tokens("1 3(a),4(b)\n5")
    assert warnings == ()
    assert [item.sequence for item in parsed] == [1, 3, 4, 5]
    assert [item.suffix_note for item in parsed] == [None, "(a)", "(b)", None]


def test_parse_step_tokens_splits_full_width_commas_after_confirmation() -> None:
    parsed, warnings = parse_step_tokens("8，10")
    assert warnings == ()
    assert [item.raw_token for item in parsed] == ["8", "10"]
    assert [item.sequence for item in parsed] == [8, 10]


def test_parse_step_tokens_splits_ideographic_comma_after_confirmation() -> None:
    parsed, warnings = parse_step_tokens("1、8 2Ўў9")
    assert warnings == ()
    assert [item.raw_token for item in parsed] == ["1", "8", "2", "9"]
    assert [item.sequence for item in parsed] == [1, 8, 2, 9]


def test_parse_step_tokens_uses_numeric_raw_token_and_preserves_suffix_note() -> None:
    parsed, warnings = parse_step_tokens("3(a),4(b),6#,10*")
    assert warnings == ()
    assert [item.raw_token for item in parsed] == ["3", "4", "6", "10"]
    assert [item.sequence for item in parsed] == [3, 4, 6, 10]
    assert [item.suffix_note for item in parsed] == ["(a)", "(b)", "#", "*"]


def test_editor_suffix_spacing_preserves_token_boundaries_and_other_notes():
    parsed, warnings = parse_step_tokens("1 2 (a) 3（2）;4 （B） 5 # 6 * 7（long）", normalize_editor_suffix=True)
    assert warnings == ()
    assert [item.sequence for item in parsed] == list(range(1, 8))
    assert [item.suffix_note for item in parsed] == [None, "(a)", "(2)", "(B)", "#", "*", "（long）"]
    parsed, warnings = parse_step_tokens("1\n(a), 2, #", normalize_editor_suffix=True)
    assert len(warnings) == 2
    assert [item.suffix_note for item in parsed] == [None, None]


def test_parse_step_tokens_reports_invalid_values() -> None:
    parsed, warnings = parse_step_tokens("A, B")
    assert parsed == ()
    assert "No valid numeric step token was found." in warnings


def test_validate_group_step_sequences_reports_duplicates_and_gaps() -> None:
    blockers = validate_group_step_sequences("Group 1", [1, 2, 2, 4])
    assert "Group 1: duplicate step sequence 2." in blockers
    assert "Group 1: missing step sequence between 2 and 4." in blockers
