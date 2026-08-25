"""Unit tests for document parsers and ingestion validation (FR-003..FR-005)."""
import io
import zipfile

import pytest

from app.rag.parsers import ParserRegistry
from app.utils.errors import ValidationError


@pytest.fixture
def registry():
    return ParserRegistry()


class TestTextParsers:
    def test_txt_parse(self, registry):
        parsed = registry.parse("notes.txt", b"Hello enterprise world.")
        assert "Hello enterprise world." in parsed.text

    def test_markdown_parse_preserves_headings(self, registry):
        parsed = registry.parse("policy.md", b"# Leave Policy\n\n20 days.")
        assert "# Leave Policy" in parsed.text

    def test_corrupted_txt_rejected(self, registry):
        with pytest.raises(ValidationError):
            registry.parse("bad.txt", b"\xff\xfe\x00invalid")


class TestParserRegistry:
    def test_unsupported_extension_rejected(self, registry):
        with pytest.raises(ValidationError) as exc:
            registry.parse("slides.pptx", b"anything")
        assert "Unsupported document format" in str(exc.value)

    def test_supported_formats_listed(self, registry):
        extensions = registry.supported_extensions
        for expected in ("pdf", "docx", "md", "txt"):
            assert expected in extensions


class TestDocxParser:
    def test_docx_parse(self, registry):
        import docx

        buffer = io.BytesIO()
        document = docx.Document()
        document.add_heading("Leave Policy", level=1)
        document.add_paragraph("Every employee receives 20 days.")
        document.save(buffer)
        parsed = registry.parse("handbook.docx", buffer.getvalue())
        assert "# Leave Policy" in parsed.text
        assert "20 days" in parsed.text

    def test_corrupted_docx_rejected(self, registry):
        with pytest.raises(ValidationError):
            registry.parse("broken.docx", b"not a real docx")


class TestIngestionValidation:
    @pytest.mark.asyncio
    async def test_size_limit_enforced(self):
        from app.config import get_settings
        from app.rag.ingestion import IngestionService

        service = IngestionService(embedding_provider=None, vector_store=None)
        oversized = b"x" * (get_settings().max_upload_size_mb * 1024 * 1024 + 1)
        with pytest.raises(ValidationError) as exc:
            service.validate_upload("big.txt", oversized)
        assert "size limit" in str(exc.value)

    @pytest.mark.asyncio
    async def test_empty_file_rejected(self):
        from app.rag.ingestion import IngestionService

        service = IngestionService(embedding_provider=None, vector_store=None)
        with pytest.raises(ValidationError):
            service.validate_upload("empty.txt", b"   ")
