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


def test_refusal_detection_recognises_real_model_phrasing():
    # Verbatim answers from the 2026-11-17 run; the old exact-phrase heuristic
    # scored every one of these as an answer, forcing refusal_correctness to 0.
    assert refusal_detected(
        "The provided evidence does not contain any information about the "
        "payroll provider the company uses."
    )
    assert refusal_detected(
        "The provided evidence does not include any information about paid "
        "sick-day accrual for contractors."
    )
    assert refusal_detected(
        "The provided evidence does not contain any information about a gym "
        "membership reimbursement program. Therefore, based on the available "
        "sources, I cannot confirm whether the company offers such a benefit."
    )
    # Plural subject and a verb outside the original list (clean-corpus run).
    assert refusal_detected(
        "The provided documents do not contain information about the schedule "
        "of the next all-hands meeting."
    )
    assert refusal_detected(
        "The provided evidence does not specify which payroll provider the "
        "company uses."
    )
    assert refusal_detected("That detail is not documented in the handbook.")
    assert refusal_detected("No record of an equity vesting schedule was found.")
    assert refusal_detected("I am unable to determine the carbon offset target.")


def test_refusal_detection_negative():
    assert not refusal_detected("Employees receive 20 annual leave days per year.")
    # A normal answer that happens to contain a negated clause is not a refusal.
    assert not refusal_detected(
        "Contractors do not receive leave, but full-time employees get 20 days "
        "per calendar year."
    )


def test_partial_answer_is_not_a_refusal():
    # Verbatim shape from q-compare-approvals: one half answered with a citation,
    # the other half declined. It satisfied a required fact, so it answered.
    partial = (
        "Any expense above the $75-per-person cap must receive VP approval in"
        " advance [Source 1]. The provided documentation does not include a"
        " description of the missed-release procedure."
    )
    assert refusal_detected(partial, facts_covered=1) is False
    # With no fact satisfied the same text is a refusal.
    assert refusal_detected(partial, facts_covered=0) is True
