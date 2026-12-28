"""Validate the expanded benchmark and corpus manifest.

Checks that every answerable question names real documents, every gold quote is
a verbatim substring of the named document, every required fact has an accepted
variant present in that document, and every unanswerable entry carries no
retrieval/fact labels. Also checks IDs and population counts.

    cd backend
    .venv/Scripts/python.exe scripts/validate_expanded_benchmark.py
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
from collections import Counter
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

from app.graph.demo import DEMO_DIR, load_gold  # noqa: E402
from app.seed import SAMPLE_DOCUMENTS  # noqa: E402

DATASET = BACKEND_ROOT / "app" / "evaluation" / "datasets" / "expanded_benchmark.json"
HARD_DATASET = BACKEND_ROOT / "app" / "evaluation" / "datasets" / "expanded_hard_subset.json"
MANIFEST = BACKEND_ROOT / "tests" / "evaluation" / "expanded_corpus_manifest.json"
CORPUS = BACKEND_ROOT / "app" / "evaluation" / "expanded_corpus"
BASE_DATASET = BACKEND_ROOT / "app" / "evaluation" / "datasets" / "retrieval_benchmark.json"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _doc_texts() -> dict[str, str]:
    texts: dict[str, str] = {}
    for doc in SAMPLE_DOCUMENTS:
        texts[doc["id"]] = doc["body"]
    for doc in load_gold()["documents"]:
        texts[doc["document_id"]] = (DEMO_DIR / doc["filename"]).read_text(encoding="utf-8")
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for doc in manifest["documents"]:
        if doc["source"] == "expanded_corpus":
            texts[doc["document_id"]] = (CORPUS / doc["filename"]).read_text(encoding="utf-8")
    return texts


def main() -> None:
    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    base_ids = {e["id"] for e in json.loads(BASE_DATASET.read_text(encoding="utf-8"))}
    texts = _doc_texts()
    doc_ids = {d["document_id"] for d in manifest["documents"]}
    assert len(dataset) == 129, len(dataset)
    assert len({e["id"] for e in dataset}) == len(dataset), "duplicate question IDs"
    assert len(doc_ids) == 24, len(doc_ids)
    assert set(texts) == doc_ids, (set(texts) ^ doc_ids)
    errors: list[str] = []
    new_checked = 0
    for entry in dataset:
        qid = entry["id"]
        if entry.get("answerable"):
            docs = entry.get("expected_document_ids") or []
            if not docs:
                errors.append(f"{qid}: answerable but no expected_document_ids")
            for doc_id in docs:
                if doc_id not in doc_ids:
                    errors.append(f"{qid}: unknown gold document {doc_id}")
                    continue
                if qid in base_ids:
                    # The original 57 entries are the frozen baseline; their
                    # labels were authored earlier and are not re-tightened here.
                    continue
                new_checked += 1
                text = texts[doc_id]
                expected = entry.get("expected") or {}
                for quote in expected.get("gold_quotes", []):
                    if _norm(quote) not in _norm(text):
                        errors.append(f"{qid}: gold quote not verbatim in {doc_id}: {quote!r}")
                for fact in expected.get("required_facts", []):
                    variants = fact.get("any_of") or []
                    if not variants:
                        errors.append(f"{qid}: empty any_of for {fact.get('id')}")
                    elif not any(_norm(v) in _norm(text) for v in variants):
                        errors.append(f"{qid}: no required-fact variant in {doc_id}: {variants!r}")
        else:
            if entry.get("expected_document_ids"):
                errors.append(f"{qid}: unanswerable has expected_document_ids")
            exp = entry.get("expected") or {}
            if exp.get("gold_quotes") or exp.get("required_facts"):
                errors.append(f"{qid}: unanswerable has retrieval/fact labels")
    if errors:
        print("\n".join(errors[:40]))
        raise SystemExit(f"validation failed with {len(errors)} error(s)")
    # Cross-document hard subset: every entry must reference two gold docs and
    # pass the same verbatim quote / required-fact checks as new labels.
    hard = json.loads(HARD_DATASET.read_text(encoding="utf-8"))
    hard_errors: list[str] = []
    source_ids = {e["id"] for e in dataset}
    if len(hard) != 24 or len({e["id"] for e in hard}) != 24:
        hard_errors.append("hard subset must contain 24 unique entries")
    for entry in hard:
        qid = entry["id"]
        docs = entry.get("expected_document_ids") or []
        if len(docs) != 2 or len(set(docs)) != 2:
            hard_errors.append(f"{qid}: expected exactly two distinct gold documents")
        for source in entry.get("source_questions", []):
            if source not in source_ids:
                hard_errors.append(f"{qid}: unknown source question {source}")
        exp = entry.get("expected") or {}
        if not exp.get("gold_quotes"):
            hard_errors.append(f"{qid}: no gold quotes")
        for quote in exp.get("gold_quotes", []):
            if not any(_norm(quote) in _norm(texts[d]) for d in docs if d in texts):
                hard_errors.append(f"{qid}: gold quote not verbatim in any gold doc: {quote!r}")
        for fact in exp.get("required_facts", []):
            variants = fact.get("any_of") or []
            if not variants or not any(_norm(v) in _norm(texts[d]) for d in docs if d in texts for v in variants):
                hard_errors.append(f"{qid}: no required-fact variant in gold docs: {variants!r}")
    if hard_errors:
        print("\n".join(hard_errors[:40]))
        raise SystemExit(f"hard-subset validation failed with {len(hard_errors)} error(s)")
    print("validation OK")
    print("documents:", len(doc_ids), "| questions:", len(dataset))
    print("new answerable labels strictly checked:", new_checked)
    print("strata:", dict(Counter(e["stratum"] for e in dataset)))
    print("answerable:", sum(1 for e in dataset if e.get("answerable")),
          "| unanswerable:", sum(1 for e in dataset if not e.get("answerable")))
    print("hard cross-document subset:", len(hard), "entries, two gold docs each; quotes/facts validated")
    print("dataset_sha256:", __import__("hashlib").sha256(DATASET.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")).hexdigest())
    print("corpus_sha256:", manifest["corpus_sha256"])


if __name__ == "__main__":
    main()
