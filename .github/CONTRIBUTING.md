# Contributing

Thanks for taking a look. This is a reference architecture / portfolio project — the
`specs/` describe intended behaviour and are the reference for requirements. See
[`docs/limitations.md`](../docs/limitations.md) for what is deliberately out of scope
and what is still a known gap.

## Before you start

- Read [`README.md`](../README.md) and [`docs/README.md`](../docs/README.md).
- Skim the relevant spec: `specs/software-requirements-specification.md`,
  `specs/software-architecture-document.md`, `specs/coding-standards.md`.
- If behaviour intentionally differs from a spec, record why in
  [`docs/development/implementation-notes.md`](../docs/development/implementation-notes.md).
- Do not commit `.env` files or real credentials.

## Development loop

1. Start the stack or its infrastructure:
   - demo: `docker compose up -d --build` (10 containers; the backend seeds on start)
   - app code local: `docker compose up -d postgres qdrant neo4j embedding-service reranker-service`,
     then `python -m uvicorn app.main:app --reload --port 8000` from `backend/` and
     `npm run dev` from `frontend/`.
2. Install dev dependencies: `cd backend && python -m pip install -r requirements.txt -r requirements-dev.txt`.
3. Make the change. Put config in `app/config.py`/environment rather than code.
4. Add or update tests under `backend/tests/`.
5. Run the checks:
   - `cd backend && pytest` — 396 non-live tests at this commit (336 unit + 59
     integration/e2e). `pytest -m live` adds the 5 Docker-dependent live-infra tests.
   - `cd frontend && npx tsc --noEmit && npm run lint && npm run build` (no frontend
     unit/e2e suite exists at this commit).
   - If you touched evaluation metrics or the gate, run the deterministic replay:
     `cd backend && python scripts/eval_gate.py --metrics-file tests/evaluation/baseline.json --check-only`.
6. Update the docs that repeat the claim you changed. Test counts, benchmark size,
   container count, and limitations appear in `README.md`, `docs/limitations.md`,
   and the relevant guide. If you change the architecture or flow, update the
   matching Mermaid source under
   `docs/architecture/diagrams/`.

## Commit and pull request expectations

- Keep changes focused; include tests and docs in the same change.
- Never describe a guard as a security boundary if it is lexical/regex-based and
  best-effort (the SQL guard is a tokenizer + allowlist, the Cypher guard is regex);
  update `docs/limitations.md` instead of overstating the control.
- Do not add claims to documentation that are not true of the code in the same commit
  (including "CI gates live metrics" — CI only runs the non-live suite and a recorded
  baseline replay).
- Fill in the PR template with what you tested and what remains uncertain.

## Reporting security issues

Please report privately rather than opening a public issue with exploit details. See
[`SECURITY.md`](./SECURITY.md).
