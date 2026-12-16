"""Filesystem tool (SAD section 30): sandboxed, read-only access to upload dir.

The agent may call this when answering requires inspecting a previously
uploaded raw document. Reads stay confined to the configured upload root.
"""
from pathlib import Path

from app.config import get_settings
from app.observability import get_logger
from app.utils.errors import ValidationError

logger = get_logger()

MAX_READ_CHARS = 4000


class FilesystemTool:
    def __init__(self, root: str | None = None):
        self._root = Path(root or get_settings().upload_dir).resolve()

    def _resolve(self, path: str) -> Path:
        try:
            candidate = (self._root / path).resolve()
        except (OSError, ValueError) as exc:
            raise ValidationError("Invalid path") from exc
        # is_relative_to compares path components, unlike the old string-prefix
        # check which allowed sibling directories such as uploads-private/.
        if not candidate.is_relative_to(self._root):
            raise ValidationError("Path escapes the allowed root")
        return candidate

    def list_files(self, subdir: str = ".") -> list[str]:
        base = self._resolve(subdir)
        if not base.is_dir():
            raise ValidationError(f"Not a directory: {subdir}")
        return sorted(p.name + ("/" if p.is_dir() else "") for p in base.iterdir())

    def read_file(self, path: str) -> str:
        target = self._resolve(path)
        if not target.is_file():
            raise ValidationError(f"Not a file: {path}")
        text = target.read_text(encoding="utf-8", errors="replace")
        return text[:MAX_READ_CHARS]


class FilesystemToolFactory:
    @staticmethod
    def create() -> FilesystemTool:
        return FilesystemTool()
