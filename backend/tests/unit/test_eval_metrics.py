"""Unit tests for the pure evaluation metric core."""
import pytest

from app.evaluation.metrics import (
    abstention_outcome,
    add_usage_metrics,
    chunk_retrieval,
    citation_quality,
    citation_report,
    document_retrieval,
    fact_present,
    hit_at_k,
    percentile,
    required_fact_coverage,
    trajectory_scores,
)

QUOTE = "Every full-time employee receives 20 annual leave days per calendar year"


class TestDocumentRetrieval:
    def test_perfect_hit(self):
        scores = document_retrieval(["d1", "d2"], ["d1", "d2"], k=2)
        assert scores == {"precision": 1.0, "recall": 1.0, "mrr": 1.0, "ndcg": 1.0}

    def test_empty_retrieval_scores_zero(self):
        scores = document_retrieval([], ["d1"], k=8)
        assert scores["precision"] == 0.0
        assert scores["recall"] == 0.0
        assert scores["mrr"] == 0.0
        assert scores["ndcg"] == 0.0

    def test_partial_hit_is_ranked(self):
        scores = document_retrieval(["x", "d1"], ["d1"], k=2)
        assert scores["precision"] == 0.5
        assert scores["recall"] == 1.0
        assert scores["mrr"] == 0.5
        assert 0.0 < scores["ndcg"] < 1.0

    def test_duplicate_documents_do_not_inflate_precision(self):
        scores = document_retrieval(["d1", "d1"], ["d1"], k=2)
        assert scores["precision"] == 0.5


class TestHitAtK:
    """hit@K answers "did the user get anything useful", not "how much"."""

    def test_hit_at_1_requires_the_top_rank(self):
        assert hit_at_k(["d1"], {"d1"}, 1) == 1.0
        assert hit_at_k(["x", "d1"], {"d1"}, 1) == 0.0

    def test_hit_at_3_looks_past_the_first_result(self):
        assert hit_at_k(["x", "d1"], {"d1"}, 3) == 1.0
        assert hit_at_k(["x", "y", "z", "d1"], {"d1"}, 3) == 0.0

    def test_empty_retrieval_misses(self):
        assert hit_at_k([], {"d1"}, 3) == 0.0


class TestPercentile:
    def test_nearest_rank(self):
        assert percentile([], 0.95) == 0.0
        assert percentile([10.0, 20.0, 30.0, 40.0], 0.5) == 20.0
        assert percentile([10.0, 20.0, 30.0, 40.0], 0.95) == 40.0

    def test_single_value_is_itself(self):
        assert percentile([7.5], 0.95) == 7.5


class TestCitationQuality:
    """Citations must support what the answer asserts, not just exist."""

    FACTS = [{"id": "cap", "any_of": ["$250"]}]

    def test_cited_source_with_the_fact_is_precise_and_complete(self):
        quality = citation_quality(
            "The hotel cap is $250 per night [Source 1].",
            ["Hotels are capped at $250 per night in tier 1 cities."],
            self.FACTS,
        )
        assert (quality.precision, quality.recall) == (1.0, 1.0)
        assert quality.asserted_facts == 1

    def test_cited_source_without_the_fact_earns_nothing(self):
        # groundedness was 1.0 here: the marker resolved to a real source that
        # said something unrelated.
        quality = citation_quality(
            "The hotel cap is $250 per night [Source 1].",
            ["Flights under six hours are booked in economy class."],
            self.FACTS,
        )
        assert (quality.precision, quality.recall) == (0.0, 0.0)

    def test_answer_without_citations_precision_zero(self):
        quality = citation_quality("The hotel cap is $250 per night.", [], self.FACTS)
        assert (quality.precision, quality.recall) == (0.0, 0.0)

    def test_refusal_has_no_applicable_citation_score(self):
        quality = citation_quality(
            "The provided documents do not contain a pension contribution rate.",
            ["Hotels are capped at $250 per night."],
            self.FACTS,
        )
        assert quality.precision is None and quality.recall is None

    def test_partial_fact_coverage_is_reflected_in_recall(self):
        facts = [{"id": "cap", "any_of": ["$250"]}, {"id": "approval", "any_of": ["VP approval"]}]
        quality = citation_quality(
            "The cap is $250 and needs VP approval [Source 1].",
            ["Hotels are capped at $250 per night."],
            facts,
        )
        assert quality.precision == 1.0
        assert quality.recall == 0.5


class TestFactMatching:
    def test_numeric_fact_does_not_match_longer_number(self):
        # The old substring check scored "5" as present in "25" and "2025".
        assert not fact_present(["5"], "Employees may carry 25 days")
        assert not fact_present(["20"], "Revenue grew in 2025")

    def test_markdown_emphasis_does_not_hide_a_fact(self):
        # The generator bolds numbers; "**three** environments" is the fact
        # "three environments" and used to score as missing.
        assert fact_present(["three environments"], "runs **three** environments")
        assert fact_present(["three environments"], "runs *three* environments")

    def test_hyphenated_compound_matches_the_open_form(self):
        assert fact_present(["20 annual leave days"], "20 annual-leave days")
        assert fact_present(["annual leave days"], "annual‑leave days")

    def test_numeric_fact_matches_whole_number(self):
        assert fact_present(["5"], "Employees may carry 5 days")
        assert fact_present(["4%"], "matched up to 4% of salary")

    def test_typographic_variants_do_not_break_matching(self):
        # Real answers from the 2026-11-17 run use U+202F before % and U+2011
        # inside hyphenated words; both used to fail the match.
        assert fact_present(["4%"], "up to 4\u202f% of salary")
        assert fact_present(["full-time"], "Each full\u2011time employee")
        assert fact_present(["20 annual leave days"], "entitled to 20\u202fannual leave days")

    def test_whitespace_and_case_are_normalized(self):
        assert fact_present(["net 30"], "Standard terms are\nNET 30 days")
        assert fact_present([QUOTE], "every full-time employee receives 20 annual leave days per calendar year")

    @pytest.mark.parametrize(
        ("variants", "text", "expected"),
        [
            # Unit-bearing facts: the number must still have digit boundaries,
            # even though the whole variant is not numeric.
            (["5 days"], "Managers receive 25 days", False),
            (["5 days"], "Employees may carry 5 days", True),
            (["4 hours"], "If not resolved within 24 hours", False),
            (["4 hours"], "Escalate within 4 hours", True),
            (["3-year"], "Laptops are replaced on a 13-year cycle", False),
            (["3-year"], "Laptops are replaced on a 3-year cycle", True),
            (["net 30"], "Payment terms are net 300 days", False),
            (["net 30"], "Payment terms are net 30 days", True),
            (["16 weeks"], "Parental leave is 116 weeks", False),
            (["16 weeks"], "Parental leave is 16 weeks", True),
            (["1.66 days"], "Accrued at 11.66 days per month", False),
            (["1.66 days"], "Accrued at 1.66 days per month", True),
            (["$400"], "Home-office stipend: $1400/year", False),
            (["$400"], "Home-office stipend: $400/year", True),
            (["CC-1042"], "Booked under cost center CC-10420", False),
            (["CC-1042"], "Booked under cost center CC-1042", True),
            (["4%"], "Matches up to 14% of salary", False),
            (["4%"], "Matches up to 4% of salary", True),
        ],
    )
    def test_digit_boundaries_apply_to_every_number_in_a_variant(
        self, variants, text, expected,
    ):
        assert fact_present(variants, text) is expected


class TestChunkRetrieval:
    def test_relevant_chunk_at_top(self):
        result = chunk_retrieval([("c1", QUOTE), ("c2", "unrelated text")], [QUOTE], k=2)
        assert result.precision == 0.5
        assert result.recall == 1.0
        assert result.mrr == 1.0
        assert result.quotes_covered == 1

    def test_no_gold_quotes_scores_zero(self):
        result = chunk_retrieval([("c1", "anything")], [], k=2)
        assert result.precision == 0.0
        assert result.recall == 0.0
        assert result.ndcg == 0.0

    def test_partial_quote_coverage(self):
        result = chunk_retrieval(
            [("c1", "unrelated"), ("c2", QUOTE), ("c3", "Hotels are capped at $220")],
            [QUOTE, "Hotels are capped at $220 per night in tier-1 cities"],
            k=3,
        )
        assert result.quotes_covered == 1
        assert result.recall == 0.5
        assert result.mrr == 0.5

    def test_duplicate_chunk_ids_count_once(self):
        result = chunk_retrieval([("c1", QUOTE), ("c1", QUOTE)], [QUOTE], k=2)
        assert result.retrieved_chunks == 1
        assert result.precision == 0.5

    def test_ndcg_is_bounded_when_several_chunks_cover_one_quote(self):
        # Each covering chunk used to count as a full gain, so one quote found
        # in three chunks scored nDCG 2.13. Relevance is now granted once.
        result = chunk_retrieval(
            [("c1", QUOTE), ("c2", QUOTE), ("c3", QUOTE)], [QUOTE], k=8,
        )
        assert result.ndcg == 1.0

    def test_ndcg_penalises_late_coverage(self):
        # Quote first covered at rank 3: 1 / log2(4) = 0.5.
        result = chunk_retrieval(
            [("c1", "unrelated"), ("c2", "also unrelated"), ("c3", QUOTE)],
            [QUOTE], k=8,
        )
        assert result.ndcg == 0.5

    def test_ndcg_awards_partial_credit_for_missing_quotes(self):
        other = "Hotels are capped at $220 per night in tier-1 cities"
        result = chunk_retrieval(
            [("c1", QUOTE), ("c2", "unrelated"), ("c3", other)],
            [QUOTE, other], k=8,
        )
        # Gains 1 and 1 at ranks 1 and 3 over an ideal of 2.
        assert result.ndcg == 0.75


class TestRequiredFacts:
    FACTS = [
        {"id": "days", "any_of": ["20 annual leave days"]},
        {"id": "carryover", "any_of": ["5 days"]},
    ]

    def test_all_facts_covered(self):
        score, covered, missing = required_fact_coverage(
            "You get 20 annual leave days and may carry 5 days.", self.FACTS,
        )
        assert score == 1.0
        assert covered == ["days", "carryover"]
        assert missing == []

    def test_missing_fact_is_reported(self):
        score, covered, missing = required_fact_coverage(
            "You get 20 annual leave days.", self.FACTS,
        )
        assert score == 0.5
        assert covered == ["days"]
        assert missing == ["carryover"]

    def test_empty_answer_scores_zero(self):
        assert required_fact_coverage("", self.FACTS)[0] == 0.0


class TestCitations:
    def test_valid_citations(self):
        report = citation_report("Answer [Source 1] and [Source 2]", source_count=2)
        assert report.total == 2
        assert report.valid == 2
        assert report.invalid == 0
        assert report.grounded is True
        assert report.indices == (1, 2)

    def test_out_of_range_citation_is_invalid(self):
        report = citation_report("Answer [Source 4]", source_count=2)
        assert report.valid == 0
        assert report.invalid == 1
        assert report.grounded is False

    def test_uncited_answer_is_not_grounded(self):
        report = citation_report("Answer without citations", source_count=3)
        assert report.total == 0
        assert report.grounded is False

    def test_fullwidth_and_narrow_space_citations_are_recognised(self):
        # 38 of 49 answers in the 2026-11-17 run cited with 【Source N】, and the
        # rest used U+202F inside ASCII brackets; only the ASCII form matched.
        report = citation_report("Answer 【Source 1】 and [Source\u202f2]", source_count=2)
        assert report.total == 2
        assert report.valid == 2
        assert report.indices == (1, 2)
        assert report.grounded is True

    def test_fullwidth_citation_beyond_source_count_is_invalid(self):
        report = citation_report("Answer 【Source 9】", source_count=3)
        assert report.valid == 0
        assert report.invalid == 1


class TestAbstention:
    def test_correct_refusal(self):
        assert abstention_outcome(False, True) == "correct_refusal"

    def test_answered_unanswerable(self):
        assert abstention_outcome(False, False) == "answered_unanswerable"

    def test_false_refusal(self):
        assert abstention_outcome(True, True) == "false_refusal"

    def test_normal_answer(self):
        assert abstention_outcome(True, False) == "answered"


class TestTrajectory:
    def test_perfect_plan(self):
        scores = trajectory_scores(["enterprise_rag"], ["enterprise_rag"])
        assert scores == {
            "tool_precision": 1.0,
            "tool_recall": 1.0,
            "tool_f1": 1.0,
            "exact_match": 1.0,
            "unnecessary_tools": 0,
            "missing_tools": 0,
        }

    def test_extra_tool_is_unnecessary(self):
        scores = trajectory_scores(["enterprise_rag", "sql"], ["enterprise_rag"])
        assert scores["tool_precision"] == 0.5
        assert scores["tool_recall"] == 1.0
        assert scores["unnecessary_tools"] == 1

    def test_missing_tool(self):
        scores = trajectory_scores([], ["graphrag", "enterprise_rag"])
        assert scores["tool_recall"] == 0.0
        assert scores["missing_tools"] == 2

    def test_exact_plan_match_requires_the_same_tool_set(self):
        assert trajectory_scores(["enterprise_rag"], ["enterprise_rag"])["exact_match"] == 1.0
        assert trajectory_scores(["enterprise_rag", "sql"], ["enterprise_rag"])["exact_match"] == 0.0
        assert trajectory_scores(["sql", "enterprise_rag"],
                                 ["enterprise_rag", "sql"])["exact_match"] == 1.0


class TestRunUsage:
    """token_cost meters answers; a run also classifies every question."""

    def test_accumulates_service_and_trajectory_batches(self):
        metrics = {}
        add_usage_metrics(metrics, {"calls": 57, "total_tokens": 40000,
                                    "prompt_tokens": 38000, "completion_tokens": 2000,
                                    "calls_without_usage": 0}, 57)
        assert metrics["llm_calls"] == 57
        assert metrics["token_cost_run_total"] == 40000
        assert metrics["token_cost_run_total_per_question"] == pytest.approx(701.8)

        add_usage_metrics(metrics, {"calls": 57, "total_tokens": 25000,
                                    "prompt_tokens": 24000, "completion_tokens": 1000,
                                    "calls_without_usage": 0}, 57)
        assert metrics["llm_calls"] == 114
        assert metrics["token_cost_run_total"] == 65000
        assert metrics["token_cost_run_total_per_question"] == pytest.approx(1140.4)

    def test_is_omitted_when_a_call_hid_its_usage(self):
        metrics = {"llm_calls": 10, "token_cost_run_total": 5000,
                   "token_cost_run_total_per_question": 100.0}
        add_usage_metrics(metrics, {"calls": 3, "total_tokens": 900,
                                    "prompt_tokens": 800, "completion_tokens": 100,
                                    "calls_without_usage": 1}, 50)
        # Under-reporting is worse than reporting nothing.
        assert "token_cost_run_total" not in metrics
        assert "llm_calls" not in metrics

    def test_is_omitted_when_no_call_was_made(self):
        metrics = {}
        add_usage_metrics(metrics, {"calls": 0, "total_tokens": 0,
                                    "prompt_tokens": 0, "completion_tokens": 0,
                                    "calls_without_usage": 0}, 57)
        assert metrics == {}
