"""Validate expanded-v2 dataset/manifest and distractor labels.

Run:
    cd backend
    .venv/Scripts/python.exe scripts/validate_expanded_v2_benchmark.py
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from app.graph.demo import DEMO_DIR, load_gold  # noqa: E402
from app.seed import SAMPLE_DOCUMENTS  # noqa: E402

V2_DATASET = BACKEND / "app/evaluation/datasets/expanded_benchmark_v2.json"
V2_MANIFEST = BACKEND / "tests/evaluation/expanded_v2_corpus_manifest.json"
V1_DATASET = BACKEND / "app/evaluation/datasets/expanded_benchmark.json"
V2_CORPUS = BACKEND / "app/evaluation/expanded_corpus_v2"
V1_CORPUS = BACKEND / "app/evaluation/expanded_corpus"


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", t).strip()


def main() -> None:
    manifest = json.loads(V2_MANIFEST.read_text(encoding="utf-8"))
    dataset = json.loads(V2_DATASET.read_text(encoding="utf-8"))
    docs = {d["document_id"]: d for d in manifest["documents"]}
    texts: dict[str, str] = {}
    for d in SAMPLE_DOCUMENTS:
        texts[d["id"]] = d["body"]
    for d in load_gold()["documents"]:
        texts[d["document_id"]] = (DEMO_DIR / d["filename"]).read_text(encoding="utf-8")
    for d in manifest["documents"]:
        if d["source"] == "expanded_corpus":
            texts[d["document_id"]] = (V1_CORPUS / d["filename"]).read_text(encoding="utf-8")
        elif d["source"] == "expanded_v2_distractors":
            texts[d["document_id"]] = (V2_CORPUS / d["filename"]).read_text(encoding="utf-8")
    errors: list[str] = []
    if len(docs) != 52 or manifest["document_count"] != 52:
        errors.append(f"manifest docs {len(docs)} != 52")
    if len(dataset) != 165 or len({e["id"] for e in dataset}) != 165:
        errors.append(f"dataset entries {len(dataset)} / ids {len({e['id'] for e in dataset})}")
    base_ids = {e["id"] for e in json.loads(V1_DATASET.read_text(encoding="utf-8"))}
    for entry in dataset:
        qid = entry["id"]
        if not entry.get("answerable"):
            if entry.get("expected_document_ids") or (entry.get("expected") or {}).get("required_facts"):
                errors.append(f"{qid}: unanswerable has labels")
            continue
        gold = entry.get("expected_document_ids") or []
        if not gold:
            errors.append(f"{qid}: missing gold docs")
        for d in gold:
            if d not in docs:
                errors.append(f"{qid}: unknown gold doc {d}")
        if qid in base_ids:
            # Frozen original 57 are exempt from the strict substring audit.
            if not any(qid == b for b in base_ids if b.startswith(("q-",))):
                pass
            continue
        exp = entry.get("expected") or {}
        for q in exp.get("gold_quotes", []):
            if not any(_norm(q) in _norm(texts.get(d, "")) for d in gold):
                errors.append(f"{qid}: quote not in gold docs: {q!r}")
        for f in exp.get("required_facts", []):
            if not any(_norm(v) in _norm(texts.get(d, "")) for d in gold for v in f.get("any_of", [])):
                errors.append(f"{qid}: required fact missing: {f.get('any_of')!r}")
    if errors:
        print("\n".join(errors[:40]))
        raise SystemExit(f"v2 validation failed: {len(errors)}")
    print("v2 validation OK")
    print("documents:", len(docs), "| questions:", len(dataset))
    print("strata:", dict(Counter(e["stratum"] for e in dataset)))
    print("answerable:", sum(1 for e in dataset if e.get("answerable")),
          "| unanswerable:", sum(1 for e in dataset if not e.get("answerable")))
    print("distractors:", sum(1 for d in docs.values() if d["source"] == "expanded_v2_distractors"))
    print("corpus_sha256:", manifest["corpus_sha256"])


if __name__ == "__main__":
    main()
