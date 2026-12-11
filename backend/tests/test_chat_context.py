"""What one execution sends to the AI, without a database (#68)."""

import logging

import pytest

from app.api.schemas import MAX_QUESTION_LENGTH
from app.services.chat_context import (
    CONTEXT_CHAR_BUDGET,
    TRAFFIC_INSTRUCTION,
    ContextPair,
    build_context,
)

INSTRUCTION_SIZE = len(TRAFFIC_INSTRUCTION.content)
SYSTEM = ("system", TRAFFIC_INSTRUCTION.content)


def roles_and_text(built):
    return [(item.role, item.content) for item in built.messages]


def test_the_question_is_added_once_after_the_pairs():
    built = build_context([ContextPair("Q1", "A1"), ContextPair("Q2", "A2")], "Q3")
    assert roles_and_text(built) == [
        SYSTEM,
        ("user", "Q1"),
        ("assistant", "A1"),
        ("user", "Q2"),
        ("assistant", "A2"),
        ("user", "Q3"),
    ]
    assert (built.pairs_sent, built.pairs_left_out, built.characters) == (2, 0, INSTRUCTION_SIZE + 10)


def test_pairs_that_fill_the_budget_exactly_are_all_sent():
    pairs = [ContextPair("a" * 3, "b" * 2), ContextPair("c" * 2, "d" * 3)]
    built = build_context(pairs, "q" * 4, budget=INSTRUCTION_SIZE + 14)
    assert (built.pairs_sent, built.pairs_left_out, built.characters) == (2, 0, INSTRUCTION_SIZE + 14)


def test_one_character_over_leaves_out_the_oldest_whole_pair():
    pairs = [ContextPair("a" * 3, "b" * 2), ContextPair("c" * 2, "d" * 3)]
    built = build_context(pairs, "q" * 5, budget=INSTRUCTION_SIZE + 14)
    assert roles_and_text(built) == [SYSTEM, ("user", "cc"), ("assistant", "ddd"), ("user", "qqqqq")]
    assert (built.pairs_sent, built.pairs_left_out, built.characters) == (1, 1, INSTRUCTION_SIZE + 10)


def test_the_kept_pairs_are_the_most_recent_ones_in_a_row():
    # The newest pair does not fit, so the older small one is not sent around it.
    pairs = [ContextPair("a", "b"), ContextPair("c" * 10, "d" * 10)]
    built = build_context(pairs, "q", budget=INSTRUCTION_SIZE + 15)
    assert roles_and_text(built) == [SYSTEM, ("user", "q")]
    assert (built.pairs_sent, built.pairs_left_out) == (0, 2)


def test_a_long_history_keeps_its_recent_pairs_under_the_default_budget():
    pairs = [ContextPair(f"Q{number}" + "가" * 900, f"A{number}" + "나" * 900) for number in range(30)]
    built = build_context(pairs, "현재 질문")
    assert built.characters <= CONTEXT_CHAR_BUDGET
    assert built.pairs_sent == 8 and built.pairs_left_out == 22
    assert built.messages[1].content.startswith("Q22") and built.messages[-2].content.startswith("A29")


def test_the_longest_valid_question_always_fits_and_is_never_cut():
    assert INSTRUCTION_SIZE + MAX_QUESTION_LENGTH <= CONTEXT_CHAR_BUDGET
    longest = "가" * MAX_QUESTION_LENGTH
    built = build_context([ContextPair("Q", "A" * CONTEXT_CHAR_BUDGET)], longest)
    assert roles_and_text(built) == [SYSTEM, ("user", longest)]
    assert built.pairs_left_out == 1


def test_a_question_over_the_budget_is_rejected_without_cutting_the_question():
    with pytest.raises(ValueError, match="exceed the input budget"):
        build_context([], "q" * (CONTEXT_CHAR_BUDGET - INSTRUCTION_SIZE + 1))


def test_building_the_context_logs_nothing(caplog):
    caplog.set_level(logging.DEBUG)
    build_context([ContextPair("비밀 질문", "비밀 답변")], "현재 질문")
    assert caplog.text == ""
