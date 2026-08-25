"""Shared text tokenization used by retrieval and vector store layers.

A single canonical implementation so keyword indexing and keyword search
use identical token sets. Both ``rag.vector_store`` and ``retrieval.strategies``
import from here.
"""
import re

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    """Lower-case alphanumeric tokenization for BM25 / keyword matching."""
    return _TOKEN_RE.findall(text.lower())
