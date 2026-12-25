"""End-to-end GraphRAG tool evaluation on the opt-in demo corpus.

Assumes scripts/seed_graph_demo.py has run (so the demo docs' derived edges and
provenance exist in Neo4j). For each gold relationship question, the LLM
generates guarded Cypher, GraphRAGTool executes it, and the script checks
whether every expected entity/fact appears in the returned records.

    cd backend
    .venv/Scripts/python.exe scripts/eval_graph_qa.py

This evaluates the graph tool's evidence rows, not final LLM answer wording.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))
os.chdir(BACKEND_ROOT)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    from app.graph import GraphClient
    from app.graph.demo import load_gold
    from app.graph.extraction import _key
    from app.models.schemas import UserProfile
    from app.tools.graph_tool import GraphRAGTool, format_graph_result
    from app.tools.llm import LLMFactory

    gold = load_gold()
    graph = GraphClient()
    tool = GraphRAGTool(graph, LLMFactory.create())
    # Evaluation uses the Administrator profile so the ACL predicates allow
    # every derived edge whose allowed_roles includes Administrator (uploads
    # include it by default; the demo docs' allowed_roles do).
    admin = UserProfile(
        id="graph-qa", email="admin@corp.local", full_name="Graph QA",
        role="Administrator", department="Engineering", country="US",
    )
    rows = []
    try:
        for item in gold["questions"]:
            expected = item["expected"]
            try:
                result = await tool.search(item["question"], admin)
                records = result["records"]
                haystack = _key(format_graph_result(result))
                matched = [name for name in expected if _key(name) in haystack]
                rows.append({
                    "id": item["id"], "question": item["question"],
                    "expected": expected, "matched": matched,
                    "complete": len(matched) == len(expected),
                    "records": len(records), "error": None,
                })
                print(f"[graph-qa] {'PASS' if len(matched) == len(expected) else 'MISS'} | {item['question']} | matched={matched}", flush=True)
            except Exception as exc:  # noqa: BLE001 — report tool/LLM failures
                rows.append({
                    "id": item["id"], "question": item["question"],
                    "expected": expected, "matched": [],
                    "complete": False, "records": 0, "error": str(exc)[:500],
                })
                print(f"[graph-qa] ERROR | {item['question']} | {exc}", flush=True)
    finally:
        await graph.close()

    passed = sum(1 for r in rows if r["complete"])
    summary = {
        "model": os.environ.get("LLM_MODEL", ""),
        "questions": len(rows),
        "complete_matches": passed,
        "accuracy": round(passed / len(rows), 4) if rows else 0.0,
        "rows": rows,
    }
    print(f"[graph-qa] complete matches: {passed}/{len(rows)}")
    if args.out:
        args.out.write_text(__import__("json").dumps(summary, indent=2), encoding="utf-8")
        print(f"wrote {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
