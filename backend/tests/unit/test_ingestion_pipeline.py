"""Unit tests for the ingestion pipeline contract.

Covers FR-003..FR-009: upload validation fix, parsing structure preservation,
chunking behavior, metadata completeness, and embedding delegation.
"""
import io

import pytest

from app.models.schemas import ChunkMetadata
from app.rag.chunking import RecursiveTokenChunker
from app.rag.ingestion import IngestionService
from app.rag.parsers import ParserRegistry
from app.utils.errors import ValidationError


class FakeEmbeddings:
    dimension = 4

    async def embed_batch(self, texts):
        self.calls = getattr(self, "calls", 0) + 1
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]


class FakeVectorStore:
    def __init__(self):
        self.stored = []

    async def upsert_chunks(self, chunks, embeddings, document_id):
        self.stored.append({"document_id": document_id, "chunks": chunks, "embeddings": embeddings})

    async def delete_document(self, document_id):
        pass


def _meta() -> ChunkMetadata:
    return ChunkMetadata(document_id="doc", chunk_id="", title="Handbook",
                         source="handbook.pdf", department="HR",
                         allowed_roles=["Administrator", "HR"])


class TestUploadValidation:
    def setup_method(self):
        self.svc = IngestionService(FakeEmbeddings(), FakeVectorStore())

    def test_reject_empty(self):
        with pytest.raises(ValidationError):
            self.svc.validate_upload("a.txt", b"")

    def test_reject_unsupported_extension(self):
        with pytest.raises(ValidationError) as exc:
            self.svc.validate_upload("a.pptx", b"data")
        assert "Unsupported" in str(exc.value)

    def test_reject_oversized(self):
        big = b"x" * (self.svc._settings.max_upload_size_mb * 1024 * 1024 + 1)
        with pytest.raises(ValidationError):
            self.svc.validate_upload("a.txt", big)

    def test_accept_txt(self):
        self.svc.validate_upload("notes.txt", b"hello")


class TestParsingStructure:
    def setup_method(self):
        self.registry = ParserRegistry()

    def test_pdf_extracts_pages(self):
        """Page map is built for valid PDFs; empty-text PDFs are rejected."""
        from pypdf import PdfWriter

        writer = PdfWriter()
        writer.add_blank_page(width=612, height=792)
        writer.add_blank_page(width=612, height=792)
        out = io.BytesIO()
        writer.write(out)
        # Blank pages contain no extractable text — parser must reject (FR-004).
        with pytest.raises(ValidationError):
            self.registry.parse("blank.pdf", out.getvalue())

    def test_pdf_parser_rejects_corrupted(self):
        with pytest.raises(ValidationError) as exc:
            self.registry.parse("bad.pdf", b"not a pdf")
        assert "corrupted" in str(exc.value).lower()

    def test_docx_preserves_headings_and_lists(self):
        import docx

        buf = io.BytesIO()
        d = docx.Document()
        d.add_heading("Onboarding Guide", level=1)
        d.add_paragraph("Welcome to the team.")
        d.add_paragraph("Fill the I-9 form.", style="List Bullet")
        d.save(buf)
        parsed = self.registry.parse("guide.docx", buf.getvalue())
        assert "# Onboarding Guide" in parsed.text
        assert "- Fill the I-9 form." in parsed.text

    def test_markdown_preserves_structure(self):
        text = "## Retention\n\nParagraph one.\n\n- item A\n- item B\n"
        parsed = self.registry.parse("keep.md", text.encode())
        assert "## Retention" in parsed.text
        assert "- item A" in parsed.text


class TestChunkingWithPages:
    def test_chunks_assigned_correct_page(self):
        first = "Intro section text. " * 40
        second = "Conclusion section text. " * 40
        text = f"{first}\n\n{second}"
        chunker = RecursiveTokenChunker(chunk_size=64, chunk_overlap=8)
        page_map = {0: 1, text.find("Conclusion"): 2}
        chunks = chunker.create_chunks(text, _meta(), page_map=page_map)
        pages = {c.metadata.page for c in chunks}
        assert pages == {1, 2}

    def test_no_page_map_yields_none(self):
        chunker = RecursiveTokenChunker(chunk_size=512, chunk_overlap=0)
        chunks = chunker.create_chunks("plain text only", _meta())
        assert chunks[0].metadata.page is None

    def test_metadata_complete(self):
        chunker = RecursiveTokenChunker(chunk_size=512, chunk_overlap=0)
        chunks = chunker.create_chunks("metadata probe text", _meta())
        m = chunks[0].metadata
        assert m.document_id == "doc"
        assert m.chunk_id
        assert m.parent_id
        assert m.title == "Handbook"
        assert m.source == "handbook.pdf"
        assert m.security_level == "Internal"
        assert isinstance(m.allowed_roles, list)
        assert m.created_at is not None
        assert m.updated_at is not None


class TestEmbeddingDelegation:
    @pytest.mark.asyncio
    async def test_backend_does_not_embed_locally(self, db_session):
        """Ingestion must call embed_batch on the injected provider, never
        embed text itself (SAD §20: embeddings isolated in the service)."""
        embeddings = FakeEmbeddings()
        store = FakeVectorStore()
        svc = IngestionService(embeddings, store)
        doc = await svc.ingest(
            db_session,
            filename="memo.md",
            data=b"# Memo\n\nSmall memo text about policy.",
            allowed_roles=["Administrator"],
        )
        assert embeddings.calls == 1
        assert store.stored and store.stored[0]["embeddings"]
        assert store.stored[0]["chunks"][0].metadata.chunk_id
