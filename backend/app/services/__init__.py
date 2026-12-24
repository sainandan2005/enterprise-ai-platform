"""Dependency container (coding standards: services receive dependencies,
they do not construct them). Built once at app startup."""
from app.agents import OrchestrationAgent
from app.config import get_settings
from app.embeddings import EmbeddingProviderFactory
from app.evaluation.service import EvaluationService
from app.graph import GraphClient
from app.graph.extraction import GraphExtractor
from app.graph.ingestion import GraphIngestionService
from app.rag.context_engineering import ContextEngineer
from app.rag.query_enhancement import QueryEnhancerFactory
from app.rag.ingestion import IngestionService
from app.rag.vector_store import VectorStoreFactory
from app.reranking import RerankerFactory
from app.retrieval import RetrievalPipeline
from app.retrieval.strategies import RetrievalStrategyFactory
from app.tools.filesystem import FilesystemToolFactory
from app.tools.graph_tool import GraphRAGTool
from app.tools.llm import LLMFactory
from app.tools.sql_tool import SqlTool


class Container:
    """Holds singletons built from configuration. Injected into routers."""

    def __init__(self):
        import httpx
        
        self._settings = get_settings()
        self.http_client = httpx.AsyncClient()
        self.llm = LLMFactory.create(self.http_client)
        # The optional judge can run on a different model id while sharing the
        # same configured endpoint; when unset it reuses the generation client.
        self.judge_llm = (
            LLMFactory.create(
                self.http_client, model=self._settings.eval_judge_model,
            )
            if self._settings.eval_judge_enabled and self._settings.eval_judge_model
            else None
        )
        self.embeddings = EmbeddingProviderFactory.create(self.http_client)
        self.vector_store = VectorStoreFactory.create()
        self.reranker = RerankerFactory.create(self.http_client)
        self.context_engineer = ContextEngineer()
        self.retrieval_strategy_factory = RetrievalStrategyFactory(self._settings, self.vector_store)
        self.query_enhancer = QueryEnhancerFactory.create(self.llm)
        self.retrieval = RetrievalPipeline(
            embeddings=self.embeddings,
            strategy_factory=self.retrieval_strategy_factory,
            query_enhancer=self.query_enhancer,
            reranker=self.reranker if self._settings.reranker_enabled else None,
            vector_store=self.vector_store,
        )
        self.sql_tool = SqlTool(self.llm)
        self.graph_client = GraphClient()
        self.graph_extractor = GraphExtractor(self.llm)
        self.graph_ingestion = GraphIngestionService(
            self.graph_client, self.graph_extractor,
            enabled=self._settings.graph_extraction_enabled,
        )
        self.ingestion = IngestionService(
            self.embeddings, self.vector_store,
            graph_ingestion=self.graph_ingestion,
        )
        self.graph_tool = GraphRAGTool(self.graph_client, self.llm)
        self.filesystem_tool = FilesystemToolFactory.create()
        self.agent = OrchestrationAgent(
            self.llm, self.retrieval, self.sql_tool, self.graph_tool,
            filesystem_tool=self.filesystem_tool,
        )
        self.evaluation = EvaluationService(
            self.retrieval, llm=self.llm, judge_llm=self.judge_llm,
        )

    async def startup(self) -> None:
        await self.vector_store.ensure_collection()
        # Verify the configured embedding dimension against what the service
        # actually loaded — a mismatch means EMBEDDING_MODEL_NAME changed
        # without updating config, and would silently corrupt retrieval.
        import httpx

        from app.observability import get_logger

        logger = get_logger()
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{self._settings.embedding_service_url}/health")
                reported = (resp.json() or {}).get("dimension")
        except Exception:
            reported = None  # service may still be starting; readiness checks cover it
        if reported is not None and reported != self._settings.embedding_dimension:
            raise RuntimeError(
                f"Embedding dimension mismatch: {self._settings.embedding_service_url} "
                f"reports dimension={reported} but EMBEDDING_DIMENSION="
                f"{self._settings.embedding_dimension}. Update configuration "
                f"or restore the original embedding model."
            )
        if reported is not None:
            logger.info("embedding dimension verified",
                        extra={"extra": {"dimension": reported}})

    async def shutdown(self) -> None:
        await self.graph_client.close()
        await self.http_client.aclose()
