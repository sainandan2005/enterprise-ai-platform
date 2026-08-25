"""Unit tests for deterministic answer-quality metrics."""
from app.evaluation.answer_metrics import (
    answer_relevancy,
    claim_faithfulness,
    refusal_detected,
    split_claims,
)

CONTEXT = (
    "Every full-time employee receives 20 annual leave days per calendar year. "
    "Employees with the title Manager or above receive 25 days. "
    "Hotels are capped at $220 per night in tier-1 cities."
)


def test_split_claims_handles_bullets_and_sentences():
    answer = "- You get 20 annual leave days.\nManagers receive 25 days!"
    claims = split_claims(answer)
    assert len(claims) == 2
    assert all("annual" in c or "Managers" in c for c in claims)


def test_faithfulness_fully_supported():
    answer = "Employees receive 20 annual leave days per calendar year."
    score, supported, total = claim_faithfulness(answer, CONTEXT)
    assert score == 1.0
    assert supported == total == 1


def test_faithfulness_penalizes_unsupported_claim():
    # Second sentence asserts a pension detail absent from context.
    answer = (
        "Employees receive 20 annual leave days per calendar year. "
        "The company pension contribution is 8 percent of salary."
    )
    score, supported, total = claim_faithfulness(answer, CONTEXT)
    assert total == 2
    assert supported == 1
    assert 0.0 < score < 1.0


def test_faithfulness_empty_answer_scores_zero():
    assert claim_faithfulness("", CONTEXT)[0] == 0.0


def test_relevancy_high_for_on_topic_answer():
    q = "How many annual leave days do employees get?"
    a = "Every full-time employee receives 20 annual leave days per calendar year."
    assert answer_relevancy(q, a) > 0.3


def test_relevancy_low_for_evasive_answer():
    q = "How many annual leave days do employees get?"
    a = "Please see the HR portal for details."
    assert answer_relevancy(q, a) < 0.15


def test_refusal_detection_positive():
    assert refusal_detected("The information is not available in the indexed documents.")
    assert refusal_detected("")


def test_refusal_detection_negative():
    assert not refusal_detected("Employees receive 20 annual leave days per year.")
