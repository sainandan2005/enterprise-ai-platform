# Contributing

Thank you — the project is a professional collaborative showcase and the specs
(`specs/*`) are binding. Read these when writing code:

- software-requirements-specification.md — what must work
- software-architecture-document.md — how it's structured
- coding-standards.md — engineering guidelines

## Development loop

1. `docker compose up -d`
2. `cd backend && python -m uvicorn app.main:app --reload --port 8000`
3. Add or update tests under `backend/tests/`
4. Ensures `pytest` before commit: `pytest` without arg runs all 132 tests + 18 live smoke tests.
5. Utilities on the app has a `GET /api/admin/users` page — admin only.

UI contribution should follow docs/README.md.
