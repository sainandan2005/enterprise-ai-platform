"""Unit tests: metadata authorization, RRF, prompt builder, calculator, validation."""
import pytest

from app.models.schemas import ChunkMetadata, RetrievedChunk, UserProfile
from app.rag.prompt_builder import build_prompt
from app.rag.vector_store import reciprocal_rank_fusion
from app.security.authorization import is_chunk_authorized
from app.tools.calculator import safe_eval
from app.tools.graph_tool import validate_cypher
from app.tools.sql_tool import validate_sql
from app.utils.errors import ValidationError

ADMIN = UserProfile(id="1", email="a@x", full_name="A", role="Administrator",
                    department="Engineering", country="US")
EMPLOYEE = UserProfile(id="2", email="e@x", full_name="E", role="Employee",
                       department="HR", country="US")
FINANCE = UserProfile(id="3", email="f@x", full_name="F", role="Finance",
                      department="Finance", country="US")


class TestMetadataAuthorization:
    def _chunk(self, roles, level):
        return ChunkMetadata(
            document_id="d", chunk_id="c", title="t", source="s",
            allowed_roles=roles, security_level=level,
        )

    def test_employee_denied_finance_only_chunk(self):
        assert not is_chunk_authorized(EMPLOYEE, self._chunk(["Finance", "Administrator"], "Internal"))

    def test_admin_sees_everything(self):
        assert is_chunk_authorized(ADMIN, self._chunk(["Finance"], "Restricted"))

    def test_finance_sees_confidential_but_not_restricted(self):
        assert is_chunk_authorized(FINANCE, self._chunk(["Finance"], "Confidential"))
        assert not is_chunk_authorized(FINANCE, self._chunk(["Finance"], "Restricted"))

    def test_employee_cannot_see_confidential(self):
        assert not is_chunk_authorized(EMPLOYEE, self._chunk(["Employee"], "Confidential"))


class TestRRF:
    def _chunk(self, chunk_id, score=0.0):
        return RetrievedChunk(
            text=f"text {chunk_id}",
            metadata=ChunkMetadata(document_id="d", chunk_id=chunk_id, title="t", source="s"),
            score=score,
        )

    def test_fusion_aggregates_scores(self):
        semantic = [self._chunk("a"), self._chunk("b")]
        keyword = [self._chunk("b"), self._chunk("c")]
        fused = reciprocal_rank_fusion([semantic, keyword])
        ids = [c.metadata.chunk_id for c in fused]
        assert ids[0] == "b"  # present in both rankings wins

    def test_fusion_preserves_uniques(self):
        fused = reciprocal_rank_fusion([[self._chunk("x")], [self._chunk("y")]])
        assert {c.metadata.chunk_id for c in fused} == {"x", "y"}


class TestPromptBuilder:
    def test_prompt_includes_question_context_and_policy(self):
        system, user = build_prompt("What is the leave policy?", "20 days.", [])
        assert "never invent facts" in system.lower()
        assert "20 days." in user
        assert "**user question:** what is the leave policy?" in user.lower() \
            or "USER QUESTION: What is the leave policy?" in user

    def test_supplementary_tool_results_embedded(self):
        _, user = build_prompt("Q2 revenue?", "", [], supplementary="| amount |\n| 1480000 |")
        assert "1480000" in user


class TestCalculator:
    def test_arithmetic(self):
        assert safe_eval("2 + 3 * 4") == 14.0
        assert safe_eval("(10 - 4) / 2") == 3.0

    def test_rejects_non_arithmetic(self):
        with pytest.raises(ValidationError):
            safe_eval("__import__('os').system('dir')")
        with pytest.raises(ValidationError):
            safe_eval("foo + 1")


class TestSqlValidation:
    def test_select_allowed(self):
        assert validate_sql("SELECT * FROM departments").startswith("SELECT")

    def test_limit_injected(self):
        assert "LIMIT" in validate_sql("SELECT * FROM departments")

    def test_write_rejected(self):
        for bad in ("DROP TABLE departments", "DELETE FROM employees",
                    "UPDATE revenue SET amount = 0", "INSERT INTO departments (name) VALUES ('x')"):
            with pytest.raises(ValidationError):
                validate_sql(bad)

    def test_multiple_statements_rejected(self):
        with pytest.raises(ValidationError):
            validate_sql("SELECT 1; SELECT 2")


class TestCypherValidation:
    def test_match_allowed(self):
        assert validate_cypher("MATCH (n) RETURN n LIMIT 5").startswith("MATCH")

    def test_write_rejected(self):
        for bad in ("CREATE (n:Employee)", "MATCH (n) DELETE n", "MATCH (n) SET n.x = 1"):
            with pytest.raises(ValidationError):
                validate_cypher(bad)
