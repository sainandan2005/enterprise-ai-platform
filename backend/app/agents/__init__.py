"""Agent orchestration with LangGraph (FR-025..FR-028; SAD section 32).

Workflow: classify → plan → execute tools → aggregate → respond.
The agent orchestrates; it contains no retrieval logic itself.
"""
import re
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.schemas import Citation, UserProfile
from app.observability import get_logger
from app.observability.metrics import tool_invocations
from app.rag.prompt_builder import build_prompt
from app.retrieval import RetrievalPipeline
from app.tools.calculator import safe_eval
from app.tools.graph_tool import GraphRAGTool, format_graph_result
from app.tools.llm import LLMProvider
from app.tools.sql_tool import SqlTool, format_sql_result
from app.utils.errors import (
    DatabaseError,
    GraphError,
    LLMError,
    RetrievalFailed,
    RerankingFailed,
)
from app.utils.errors import PlatformError

logger = get_logger()

CATEGORIES = [
    "enterprise_documents",
    "structured_data",
    "relationship_query",
    "calculation",
    "multi_source",
    "general_conversation",
]

CLASSIFICATION_PROMPT = f"""Classify the user's question into exactly one category:

- enterprise_documents: questions about policies, documents, procedures, benefits, guides, resumes, or specific people. Questions about a named person's internship, education, work history, skills, or uploaded profile count here.
- structured_data: questions about revenue, employees, departments, budgets, leave balances
- relationship_query: who reports to whom, who works on which project, technology dependencies
- calculation: pure arithmetic or math
- multi_source: needs more than one category (e.g., revenue AND policy)
- general_conversation: ONLY explicit greetings, thanks, identity questions, or capability questions such as "What can you do?"; not substantive questions. If unsure between enterprise_documents and general_conversation, choose enterprise_documents. Do not choose general_conversation for a question about a named person, resume, internship, or work history.

Categories: {', '.join(CATEGORIES)}

Output ONLY the category name. Nothing else."""

# Prompt improvement: teach the model about file lookups on previously-uploaded docs.
FS_HINT = " Use filesystem when the question refers to a recently uploaded raw file."

_SMALL_TALK_PHRASES = frozenset({
    "hi", "hello", "hey", "hi there", "hello there", "thanks", "thank you",
    "good morning", "good afternoon", "good evening", "bye", "goodbye",
    "how are you", "how are you doing", "how's it going", "who are you",
    "what can you do", "what can you help with", "what can you help me with",
    "how can you help", "how can you help me", "can you help me",
})


def _is_explicit_small_talk(question: str) -> bool:
    """Only greetings/small talk may skip retrieval; substantive questions route to RAG."""
    clean = question.strip().lower().strip("!? .")
    return clean in _SMALL_TALK_PHRASES


class AgentState(TypedDict, total=False):
    question: str
    user: UserProfile
    db: Any
    classification: str
    plan: list[str]
    tool_results: dict[str, str]
    search_result: Any
    context: dict[str, Any]
    answer: str
    citations: list[Citation]
    tools_used: list[str]


class OrchestrationAgent:
    """LangGraph agent: decides HOW a request is solved, stores nothing itself."""

    def __init__(
        self,
        llm: LLMProvider,
        retrieval: RetrievalPipeline,
        sql_tool: SqlTool,
        graph_tool: GraphRAGTool,
        filesystem_tool=None,
    ):
        self._llm = llm
        self._retrieval = retrieval
        self._sql = sql_tool
        self._graph = graph_tool
        self._fs = filesystem_tool
        self._graph_app = self._build_graph()

    # -- nodes -----------------------------------------------------------------
    async def _classify(self, state: AgentState) -> AgentState:
        question = state["question"]
        try:
            classification = await self._classify_query(question)
            logger.info("query classified", extra={"extra": {"classification": classification}})
            return {**state, "classification": classification}
        except Exception as e:
            get_logger().error(f"Classification failed: {e}")
            return {**state, "classification": "enterprise_documents"}

    async def _classify_query(self, question: str) -> str:
        classification = None
        try:
            raw = (await self._llm.complete(CLASSIFICATION_PROMPT, question, temperature=0.0)).strip().lower()
            for category in CATEGORIES:
                if category in raw:
                    classification = category
                    break
        except Exception:
            pass
        if classification is None:
            classification = self._heuristic_classify(question)
        if classification == "general_conversation" and not _is_explicit_small_talk(question):
            classification = self._heuristic_classify(question)
            if classification == "general_conversation":
                classification = "enterprise_documents"
        return classification

    @staticmethod
    def _looks_like_document_question(question: str) -> bool:
        """Resume/profile questions are document questions, not small talk."""
        q = question.lower()
        terms = (
            "resume", "curriculum vitae", "work experience", "work history",
            "education", "university", "college", "graduated", "studied",
            "certification", "employment", "internship",
        )
        return any(term in q for term in terms) or bool(re.search(r"\bintern(ship)?\b", q))

    @staticmethod
    def _heuristic_classify(question: str) -> str:
        """Keyword fallback so classification works even if the LLM is down."""
        q = question.lower()
        if any(t in q for t in ("report to", "works on", "manages", "dependency", "depends on", "hierarchy")):
            return "relationship_query"
        if any(t in q for t in ("revenue", "employee", "department", "budget", "leave balance", "salary")):
            return "structured_data"
        if re.search(r"\d+\s*[-+*/^%]\s*\d+", q):
            return "calculation"
        if any(t in q for t in ("policy", "document", "procedure", "handbook", "guideline", "benefit", "resume", "who is", "internship", "work experience", "education", "university", "college", "certification")):
            return "enterprise_documents"
        if _is_explicit_small_talk(question):
            return "general_conversation"
        # Default to RAG for all other queries
        return "enterprise_documents"

    def _plan(self, state: AgentState) -> AgentState:
        """Source-of-truth-first routing: minimum required tools only (FR-028)."""
        classification = state["classification"]
        plan_map = {
            "enterprise_documents": ["enterprise_rag"],
            "structured_data": ["sql"],
            "relationship_query": ["graphrag", "enterprise_rag"],
            "calculation": ["calculator"],
            "multi_source": ["sql", "enterprise_rag"],
            "general_conversation": [],
        }
        plan = plan_map.get(classification, ["enterprise_rag"])
        # If the user explicitly references a recently uploaded file, add filesystem.
        if state["classification"] == "enterprise_documents":
            q = state["question"].lower()
            phrases = ("file", "upload", "uploaded document", "report i sent")
            if any(p in q for p in phrases):
                if "filesystem" not in plan:
                    plan = ["filesystem"] + plan
        return {**state, "plan": plan, "tool_results": {}, "citations": [], "tools_used": []}

    async def _execute_tools(self, state: AgentState) -> AgentState:
        results: dict[str, str] = {}
        citations: list[Citation] = []
        search_result = None
        tools_used: list[str] = []
        db: AsyncSession = state["db"]
        question = state["question"]

        async def _execute_one(tool: str) -> None:
            """Run one tool. Retries once on transient (infra/network) errors only;
            validation and other deterministic failures fail immediately."""
            last_exc: Exception | None = None
            for attempt in (1, 2):
                try:
                    if tool == "enterprise_rag":
                        search_result = await self._retrieval.retrieve(
                            question, state["user"],
                            classification=state.get("classification"),
                            db=db,
                        )
                        from app.rag.context_engineering import ContextEngineer
                        # FR-016: parent expansion happens here, between retrieval
                        # and prompt construction — never inside the retrieval layer.
                        parent_texts = (
                            await self._retrieval.fetch_parent_texts(search_result.parent_ids)
                            if search_result.parent_ids else {}
                        )
                        context = ContextEngineer().build(
                            search_result.chunks, parent_texts=parent_texts
                        )
                        state["search_result"] = search_result
                        state["context"] = context
                        state["citations"] = context["citations"]
                        if context["context"]:
                            results["enterprise_rag"] = "Retrieved evidence attached as context."
                        else:
                            results["enterprise_rag"] = "No authorized documents matched."
                    elif tool == "sql":
                        sql_result = await self._sql.natural_language_query(db, question)
                        results["sql"] = format_sql_result(sql_result)
                    elif tool == "graphrag":
                        graph_result = await self._graph.search(question, state["user"])
                        results["graphrag"] = format_graph_result(graph_result)
                    elif tool == "calculator":
                        results["calculator"] = f"{question} = {safe_eval(question)}"
                    elif tool == "filesystem":
                        results["filesystem"] = (
                            "Uploaded files: "
                            + ", ".join(self._fs.list_files()[:20])
                            if self._fs else "Filesystem tool unavailable."
                        )
                    return
                except Exception as exc:  # noqa: BLE001 — tool boundary
                    # Retry only transient failures (network/infra/LLM 5xx).
                    # Deterministic errors (ValidationError etc.) fail fast:
                    # re-running the same call would produce the same result.
                    from app.utils.errors import PlatformError
                    if isinstance(exc, PlatformError) and not isinstance(
                        exc, (LLMError, DatabaseError, GraphError,
                              RetrievalFailed, RerankingFailed)
                    ):
                        results[tool] = f"tool_error: {exc}"
                        logger.error("tool failed (non-transient; no retry)",
                                     extra={"tool": tool, "extra": {"error": str(exc)}})
                        return
                    last_exc = exc
                    logger.info("transient tool failure; retrying once",
                                extra={"tool": tool, "extra": {"attempt": attempt, "error": str(exc)}})
            results[tool] = f"tool_error: {last_exc}"
            logger.error("tool failed twice", extra={"tool": tool, "extra": {"error": str(last_exc)}})

        for tool in state["plan"]:
            tool_invocations.labels(tool=tool).inc()
            tools_used.append(tool)
            # All tools go through the same path with identical retry semantics.
            await _execute_one(tool)

        return {**state, "tool_results": results, "citations": state.get("citations", []), "tools_used": tools_used}

    async def _aggregate(self, state: AgentState) -> AgentState:
        """Build the answer prompt and generate the final answer via complete().

        Non-streaming callers get a single string. Streaming callers bypass
        the graph entirely (run_pipeline + stream_answer), so no async
        generator ever passes through LangGraph state.
        """
        from app.observability.tracing import span
        context = state.get("context") or {}
        supplementary = "\n\n".join(
            f"### {tool}\n{output}" for tool, output in state["tool_results"].items()
            if tool != "enterprise_rag"
        ) or None
        with span("agent.prompt_build"):
            system, user = build_prompt(
                state["question"], context.get("context", ""),
                state.get("citations", []), supplementary=supplementary,
            )
        try:
            answer = await self._llm.complete(system, user)
        except Exception as exc:
            logger.error("answer generation failed",
                         extra={"extra": {"error": str(exc)}})
            answer = ""
        return {**state, "answer": answer}

    def _build_graph(self) -> Any:
        graph = StateGraph(AgentState)
        graph.add_node("classify", self._classify)
        graph.add_node("planner", self._plan)  # 'plan' collides with state key in langgraph
        graph.add_node("execute_tools", self._execute_tools)
        graph.add_node("aggregate", self._aggregate)

        graph.set_entry_point("classify")
        graph.add_edge("classify", "planner")
        graph.add_edge("planner", "execute_tools")
        graph.add_edge("execute_tools", "aggregate")
        graph.add_edge("aggregate", END)
        return graph.compile()

    # -- public API --------------------------------------------------------------
    async def run(self, question: str, user: UserProfile, db: AsyncSession) -> AgentState:
        """Full non-streaming run (for non-streaming /chat endpoint).

        _aggregate now calls complete() directly, so the graph returns the
        final answer — no post-graph buffering needed here.
        """
        initial: AgentState = {"question": question, "user": user, "db": db}
        state = await self._graph_app.ainvoke(initial)
        return {**state, "answer": state.get("answer", "")}

    async def run_pipeline(self, question: str, user: UserProfile, db: AsyncSession) -> AgentState:
        """Run classify→plan→tools only. Returns state with context+citations.
        The caller is responsible for calling build_prompt and streaming the LLM.
        This avoids passing async generators through LangGraph state.
        """
        state: AgentState = {"question": question, "user": user, "db": db}
        state = await self._classify(state)
        state = self._plan(state)
        state = await self._execute_tools(state)
        return state

    def build_answer_prompt(self, state: AgentState) -> tuple[str, str]:
        """Build the (system, user) prompt from a post-pipeline state."""
        from app.observability.tracing import span
        context = state.get("context") or {}
        supplementary = "\n\n".join(
            f"### {tool}\n{output}" for tool, output in state["tool_results"].items()
            if tool != "enterprise_rag"
        ) or None
        with span("agent.prompt_build"):
            system, user_prompt = build_prompt(
                state["question"], context.get("context", ""),
                state.get("citations", []), supplementary=supplementary,
            )
        return system, user_prompt

    def stream_answer(self, system: str, user_prompt: str):
        """Return the LLM async generator directly for streaming."""
        return self._llm.stream(system, user_prompt)
