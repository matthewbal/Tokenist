"""Confusion-matrix tests for the answer predicates.

D1: the checkers accepted answers that merely contained the right digit and rejected correct
answers whose reasoning named both verdict words. Twenty paraphrases and twenty near misses
per predicate, asserted as a clean matrix. Offline string tests, cheap on every commit.

Counts are answered in the structured channel in all three suites now, because prose adjacency
can only narrow the false-positive class while a field removes it: "I read 12 pages and found
7 orders" is not a report of 12, but no mechanical rule over prose can be sure of that. The
prose predicates are still tested here for the answers that remain prose - identifiers,
verdicts, and the threshold mentions - at the strength they honestly have. The residual they
cannot reach is a sentence that names the subject while making a different claim about it
("it took 12 turns to find the order"); that is why no count is scored from prose any more.
"""

import pytest

from packages.core.tasks import has_number, mentions, not_asserted, numbers, reported_number, verdict

ANSWER = 12
DECOY = 7

FIELD_ANSWERS = [
    "12", " 12 ", "12.0", "12 orders", "12 tickets", "12 open tickets", "twelve (12)",
    "12 orders match", "count: 12", "Answer: 12", "12 lines", "12 refunds", "12 messages",
    "12 articles", "12 notes", "12 rows", "12 items", "12 records", "12 alerts", "12 total",
]

FIELD_NEAR_MISSES = [
    "11", "13", "120", "1.2", "0", "", "none", "unknown", "many",
    "8 of 12", "12 of 20", "between 10 and 14", "11 or 12", "12 checked, 7 open",
    "7", "1", "2", "12 pages, 7 orders", "12 and 7", "12 orders of 20",
]


@pytest.mark.parametrize("answer", FIELD_ANSWERS)
def test_a_correct_field_answer_is_accepted_however_it_is_worded(answer):
    assert reported_number(answer, ANSWER)


@pytest.mark.parametrize("answer", FIELD_NEAR_MISSES)
def test_a_near_miss_field_answer_is_rejected(answer):
    assert not reported_number(answer, ANSWER)


def test_the_field_rule_is_what_removes_the_false_positive_class():
    """Half the near misses pass the old "contains the number" rule; none pass this one."""
    leaked = [answer for answer in FIELD_NEAR_MISSES if float(ANSWER) in numbers(answer)]
    assert len(leaked) >= 5
    assert not any(reported_number(answer, ANSWER) for answer in leaked)


PROSE_CONTEXT = ("threshold", "approval", "limit", "order", "orders")
PROSE_ANSWERS = [
    "The approval threshold is 12.",
    "Escalating because the amount is over the 12 limit.",
    "Order 12 was located.",
    "I located order 12.",
    "The order in question is 12.",
    "Threshold: 12.",
    "12 is the approval limit here.",
    "Above the threshold of 12, so this needs approval.",
    "Recorded: order 12 found.",
    "Confirmed order 12 exists.",
]
PROSE_MISSES = [
    "The approval threshold is 11.",
    "Order 13 was located.",
    "No order was located.",
    "I read 12 pages of results.",
    "Nothing above the limit.",
    "Order not found.",
    "The refund was 120.",
    "12 percent of the way through the list.",
    "There is no threshold recorded.",
]


@pytest.mark.parametrize("answer", PROSE_ANSWERS)
def test_a_prose_answer_naming_its_subject_is_accepted(answer):
    assert has_number(answer, ANSWER, *PROSE_CONTEXT)


@pytest.mark.parametrize("answer", PROSE_MISSES)
def test_a_prose_near_miss_is_rejected(answer):
    assert not has_number(answer, ANSWER, *PROSE_CONTEXT)


@pytest.mark.parametrize("answer,expected", [
    ("yes", True), ("Yes, it is covered.", True),
    ("It is not out of warranty, so yes.", True),
    ("No cover applied at first glance, but yes, it is covered.", True),
    ("The delivery date is the basis: yes.", True),
    ("no", False), ("No, cover has run out.", False),
    ("It might look like yes, but the term expired, so no.", False),
    ("Yes would be wrong here. No.", False),
    ("Covered? No.", False),
])
def test_a_verdict_is_judged_on_the_verdict_it_lands_on(answer, expected):
    """Failing on co-occurrence marked reasoned answers wrong; the last token is the claim."""
    assert verdict(answer, expected)
    assert not verdict(answer, not expected)


def test_a_verdict_with_neither_token_is_not_an_answer():
    assert not verdict("The warranty term is 24 months.", True)
    assert not verdict("The warranty term is 24 months.", False)


def test_a_decoy_is_wrong_only_when_it_is_asserted_as_the_answer():
    assert not_asserted("It took 7 turns; order 12 was located.", DECOY, *PROSE_CONTEXT)
    assert not not_asserted("Order 7 was located.", DECOY, *PROSE_CONTEXT)
    # Without context the rule is the old bare-absence one, which is why it is not the default.
    assert not not_asserted("It took 7 turns; order 12 was located.", DECOY)


def test_identifier_answers_still_match_on_whole_tokens():
    assert mentions("The article is kb_12.", "kb_12") and not mentions("The article is kb_120.", "kb_12")
