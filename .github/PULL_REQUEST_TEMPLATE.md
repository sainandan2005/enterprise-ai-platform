## Summary

## How to test
1. `docker compose up -d`
2. `cd backend && pytest`
3. `cd frontend && npm run build && npm run lint`

## Checklist
- [ ] All tests pass (`pytest`)
- [ ] Code reads well (small functions, type hints)
- [ ] No secrets added (`.env`, `.env.*` never committed)
- [ ] Architecture defaults preserved (existing /api/v1 behaviors)
- [ ] Documentation updated to stand-up parts repointed
