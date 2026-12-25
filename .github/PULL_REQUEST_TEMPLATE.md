## Summary

<!-- What changed and why. Link related issues/specs. -->

## How to test

1. `docker compose up -d` (or run the infra services only for local development)
2. `cd backend && pytest` — non-live suite (387 tests at the time of writing)
3. `cd backend && pytest -m live` — only if you changed live infrastructure paths and
   have the Docker stack running
4. `cd frontend && npx tsc --noEmit && npm run lint && npm run build`
5. Evaluation changes only:
   `cd backend && python scripts/eval_gate.py --metrics-file tests/evaluation/baseline.json --check-only`

## Checklist

- [ ] All non-live tests pass (`cd backend && pytest`)
- [ ] Frontend type-check, lint, and build pass (if frontend changed)
- [ ] Code reads well: small functions, type hints, no unnecessary dependencies
- [ ] No secrets or `.env` files added
- [ ] Existing `/api/v1` behaviour preserved or the change is documented
- [ ] Tests added/updated for behaviour changes
- [ ] Documentation updated where it states a fact this PR changes
      (`README.md`, `docs/`, `.github/` community docs, Mermaid diagrams)
- [ ] Known limitations recorded in `docs/limitations.md` rather than overstated
- [ ] No claim added that CI gates live benchmark metrics (CI only runs the non-live
      suite and a recorded-baseline replay)

## Remaining uncertainty / follow-ups

<!-- Anything reviewers should know: flaky tests, unverified claims, follow-up work. -->
