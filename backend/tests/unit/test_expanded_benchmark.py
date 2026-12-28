"""Expanded benchmark integrity checks (kept separate from the committed baseline)."""
from pathlib import Path

from app.evaluation.service import dataset_hash, load_dataset

BACKEND = Path(__file__).resolve().parents[2]
EXPANDED = BACKEND / "app" / "evaluation" / "datasets" / "expanded_benchmark.json"
MANIFEST = BACKEND / "tests" / "evaluation" / "expanded_corpus_manifest.json"


def test_expanded_benchmark_is_separate_from_the_default_suite():
    assert len(load_dataset()) == 57
    expanded = load_dataset(EXPANDED)
    assert len(expanded) == 129
    assert len({entry["id"] for entry in expanded}) == 129
    assert dataset_hash(EXPANDED) != dataset_hash()


def test_expanded_manifest_has_24_unique_documents():
    import json

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    docs = manifest["documents"]
    assert manifest["document_count"] == 24
    assert len(docs) == 24
    assert len({d["document_id"] for d in docs}) == 24
    assert len({d["sha256"] for d in docs}) == 24


def test_expanded_strata_and_unanswerable_labels():
    from collections import Counter

    expanded = load_dataset(EXPANDED)
    counts = Counter(e["stratum"] for e in expanded)
    assert counts == {"single_fact": 64, "multi_hop": 26, "comparative": 23, "unanswerable": 16}
    for entry in expanded:
        if not entry.get("answerable"):
            assert entry.get("expected_document_ids") == []
            assert entry["expected"]["gold_quotes"] == []
            assert entry["expected"]["required_facts"] == []
            assert entry.get("expect_refusal") is True


def test_hard_cross_document_subset_has_two_gold_docs_per_question():
    import json

    hard = json.loads(
        (BACKEND / "app" / "evaluation" / "datasets" / "expanded_hard_subset.json")
        .read_text(encoding="utf-8")
    )
    expanded_ids = {e["id"] for e in load_dataset(EXPANDED)}
    assert len(hard) == 24
    assert len({e["id"] for e in hard}) == 24
    for entry in hard:
        assert entry["answerable"] is True
        assert entry["stratum"] == "multi_document"
        assert len(set(entry["expected_document_ids"])) == 2
        assert all(source in expanded_ids for source in entry["source_questions"])
