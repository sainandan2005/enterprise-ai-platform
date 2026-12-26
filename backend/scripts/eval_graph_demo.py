"""Extraction-quality evaluation for the opt-in GraphRAG demo corpus.

    cd backend
    .venv/Scripts/python.exe scripts/eval_graph_demo.py

Runs the live GraphExtractor over the two relationship-rich demo documents and
compares its validated entity/relationship triples with app/graph/demo_docs/
gold.json. It does not write to Neo4j or Qdrant. Use scripts/seed_graph_demo.py
to actually ingest the docs and populate provenance edges.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))
os.chdir(BACKEND_ROOT)


def _entity_key(entity) -> tuple[str, str]:
    from app.graph.extraction import _key
    kind = entity["type"] if isinstance(entity, dict) else entity.type
    name = entity["name"] if isinstance(entity, dict) else entity.name
    return (kind, _key(name))


def _relation_key(rel) -> tuple[str, str, str]:
    from app.graph.extraction import _key
    if isinstance(rel, dict):
        return (rel["type"], _key(rel["source"]), _key(rel["target"]))
    return (rel.type, _key(rel.source), _key(rel.target))


def _prf(pred: set, gold: set) -> dict:
    tp = len(pred & gold)
    p = tp / len(pred) if pred else 0.0
    r = tp / len(gold) if gold else 0.0
    f1 = 2 * p * r / (p + r) if (p + r) else 0.0
    return {
        "precision": round(p, 4), "recall": round(r, 4), "f1": round(f1, 4),
        "true_positive": tp, "predicted": len(pred), "gold": len(gold),
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    from app.graph.demo import chunks_for_document, load_gold
    from app.graph.extraction import GraphExtractor
    from app.tools.llm import LLMFactory

    gold = load_gold()
    extractor = GraphExtractor(LLMFactory.create())
    pred_entities = set()
    pred_relationships = set()
    gold_entities = set()
    gold_relationships = set()
    per_document = []
    for doc in gold["documents"]:
        chunks = chunks_for_document(doc)
        extracted = await extractor.extract_document(chunks)
        pe = {_entity_key(e) for e in extracted.entities}
        pr = {_relation_key(r) for r in extracted.relationships}
        ge = {_entity_key(e) for e in doc["entities"]}
        gr = {_relation_key(r) for r in doc["relationships"]}
        pred_entities |= pe
        pred_relationships |= pr
        gold_entities |= ge
        gold_relationships |= gr
        per_document.append({
            "document_id": doc["document_id"],
            "chunks": len(chunks),
            "entities": {"predicted": len(pe), "gold": len(ge), **_prf(pe, ge)},
            "relationships": {"predicted": len(pr), "gold": len(gr), **_prf(pr, gr)},
            "predicted_relationships": [
                {"type": r.type, "source": r.source, "target": r.target,
                 "evidence": r.evidence, "chunk_id": r.chunk_id}
                for r in extracted.relationships
            ],
        })
        print(f"[eval-graph] {doc['document_id']}: chunks={len(chunks)} "
              f"entities={len(pe)} relationships={len(pr)}", flush=True)

    summary = {
        "model": os.environ.get("LLM_MODEL", ""),
        "documents": len(gold["documents"]),
        "entities": _prf(pred_entities, gold_entities),
        "relationships": _prf(pred_relationships, gold_relationships),
        "per_document": per_document,
    }
    print(json.dumps({
        "model": summary["model"],
        "documents": summary["documents"],
        "entities": summary["entities"],
        "relationships": summary["relationships"],
    }, indent=2))
    if args.out:
        args.out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"wrote {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
