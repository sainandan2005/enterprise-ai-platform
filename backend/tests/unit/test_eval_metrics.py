"""Unit tests for the pure evaluation metric core."""
from app.evaluation.metrics import (
    abstention_outcome,
    chunk_retrieval,
    citation_report,
    document_retrieval,
    fact_present,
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


class TestFactMatching:
    def test_numeric_fact_does_not_match_longer_number(self):
        # The old substring check scored "5" as present in "25" and "2025".
        assert not fact_present(["5"], "Employees may carry 25 days")
        assert not fact_present(["20"], "Revenue grew in 2025")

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
        assert scores["tool_precision"] == 1.0
        assert scores["tool_recall"] == 0.0
        assert scores["missing_tools"] == 2
