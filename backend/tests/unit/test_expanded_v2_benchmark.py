"""Expanded-v2 corpus/dataset integrity tests (distractor-hardened suite)."""
from pathlib import Path

import json
from collections import Counter

BACKEND = Path(__file__).resolve().parents[2]
V2_DATASET = BACKEND / "app/evaluation/datasets/expanded_benchmark_v2.json"
V2_MANIFEST = BACKEND / "tests/evaluation/expanded_v2_corpus_manifest.json"


def test_expanded_v2_manifest_and_counts():
    manifest = json.loads(V2_MANIFEST.read_text(encoding="utf-8"))
    docs = manifest["documents"]
    assert manifest["document_count"] == 52
    assert len(docs) == 52
    assert len({d["document_id"] for d in docs}) == 52
    assert sum(1 for d in docs if d["source"] == "expanded_v2_distractors") == 28


def test_expanded_v2_dataset_has_multi_document_questions():
    dataset = json.loads(V2_DATASET.read_text(encoding="utf-8"))
    assert len(dataset) == 165
    assert len({e["id"] for e in dataset}) == 165
    counts = Counter(e["stratum"] for e in dataset)
    assert counts["multi_document"] == 36
    assert sum(1 for e in dataset if e.get("answerable")) == 149
    assert sum(1 for e in dataset if not e.get("answerable")) == 16
    for entry in dataset:
        if entry["stratum"] == "multi_document":
            assert entry["answerable"] is True
            assert len(set(entry["expected_document_ids"])) >= 2
