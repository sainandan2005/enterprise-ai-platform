"""Document parsers preserving logical structure (FR-005)."""
from abc import ABC, abstractmethod

from app.utils.errors import ValidationError


class ParsedDocument:
    def __init__(self, text: str, page_map: dict[int, int] | None = None):
        """text holds the full extracted text; page_map optionally maps
        character offsets to 1-based page numbers (preserved when available)."""
        self.text = text
        self.page_map = page_map or {}


class DocumentParser(ABC):
    supported_types: list[str] = []

    @abstractmethod
    def parse(self, data: bytes) -> ParsedDocument:
        ...


class TxtParser(DocumentParser):
    supported_types = ["txt"]

    def parse(self, data: bytes) -> ParsedDocument:
        try:
            return ParsedDocument(text=data.decode("utf-8"))
        except UnicodeDecodeError as exc:
            raise ValidationError("TXT file is not valid UTF-8 — corrupted file rejected") from exc


class MarkdownParser(DocumentParser):
    supported_types = ["md", "markdown"]

    def parse(self, data: bytes) -> ParsedDocument:
        try:
            return ParsedDocument(text=data.decode("utf-8"))
        except UnicodeDecodeError as exc:
            raise ValidationError("Markdown file is not valid UTF-8 — corrupted file rejected") from exc


class PdfParser(DocumentParser):
    supported_types = ["pdf"]

    def parse(self, data: bytes) -> ParsedDocument:
        import io

        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(data))
        except Exception as exc:
            raise ValidationError(f"PDF is corrupted or unreadable: {exc}") from exc

        pages: list[str] = []
        page_map: dict[int, int] = {}
        offset = 0
        for index, page in enumerate(reader.pages, start=1):
            extracted = page.extract_text() or ""
            page_map[offset] = index
            pages.append(extracted)
            offset += len(extracted) + 2
        if not any(p.strip() for p in pages):
            raise ValidationError("PDF contains no extractable text")
        return ParsedDocument(text="\n\n".join(pages), page_map=page_map)


class DocxParser(DocumentParser):
    supported_types = ["docx"]

    def parse(self, data: bytes) -> ParsedDocument:
        import io

        import docx

        try:
            document = docx.Document(io.BytesIO(data))
        except Exception as exc:
            raise ValidationError(f"DOCX is corrupted or unreadable: {exc}") from exc

        blocks: list[str] = []
        for paragraph in document.paragraphs:
            text = paragraph.text.strip()
            if not text:
                continue
            style = (paragraph.style.name or "").lower()
            if style.startswith("heading"):
                level = "".join(ch for ch in style if ch.isdigit()) or "2"
                blocks.append(f"{'#' * int(level)} {text}")
            elif style.startswith("list"):
                blocks.append(f"- {text}")
            else:
                blocks.append(text)
        if not blocks:
            raise ValidationError("DOCX contains no extractable text")
        return ParsedDocument(text="\n\n".join(blocks))


class ParserRegistry:
    """Routes files to their parser by extension; unknown types rejected (FR-004)."""

    def __init__(self):
        parsers: list[DocumentParser] = [TxtParser(), MarkdownParser(), PdfParser(), DocxParser()]
        self._parsers = {ext: p for p in parsers for ext in p.supported_types}

    @property
    def supported_extensions(self) -> list[str]:
        return sorted(self._parsers.keys())

    def parse(self, filename: str, data: bytes) -> ParsedDocument:
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        parser = self._parsers.get(ext)
        if parser is None:
            raise ValidationError(
                f"Unsupported document format '.{ext}'. "
                f"Supported formats: {', '.join(self.supported_extensions)}"
            )
        return parser.parse(data)
