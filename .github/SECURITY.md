# Security Policy

Please do not open public issues for secret keys, authentication bypasses, or
authorization leaks. Report privately by contacting the maintainer through the email on
their GitHub profile, with reproduction steps and affected paths. This is a portfolio /
reference-architecture project, so response is best-effort; there is no bug bounty.

See [`docs/limitations.md`](../docs/limitations.md#security-boundaries) for the known
security boundaries before reporting: the SQL guard is a lexical tokenizer + allowlist
(not a full parser or a database-enforced read-only role), raw Cypher still uses a regex guard and is Administrator-only, natural-language GraphRAG
is ACL-scoped via single-hop templates, MCP identity is caller-asserted, SQL result rows
are not role-scoped, and the Compose stack uses development credentials. Reports that restate these known
limits are still welcome if you have a concrete exploit path, but please check the page
first.

The requirements context is
[`specs/software-requirements-specification.md`](../specs/software-requirements-specification.md)
section 19.

## Secrets handling

- `.env` files are listed in `.gitignore` and must never be committed; `.env.example`
  contains placeholders only.
- `LLM_API_KEY`, `SECRET_KEY`, `NEO4J_PASSWORD`, `DATABASE_URL` credentials, and
  `SEED_DEFAULT_PASSWORD` are supplied through the environment at deploy time.
  `LLM_BASE_URL` and `LLM_MODEL` are provider/model configuration and have no defaults;
  all three `LLM_*` values are required for LLM-backed features.
- `SECRET_KEY` is enforced outside `APP_ENV=development`; `NEO4J_PASSWORD` has no
  default and Compose fails fast if it is unset; `SEED_DEFAULT_PASSWORD` is required
  outside development (in development an unset value generates a random one-time
  password for newly created demo accounts).
- Demo account passwords are derived from `SEED_DEFAULT_PASSWORD` as
  `<base>-<role-lowercase>`; there is no shared hardcoded demo password, and re-running
  the seeder never resets existing users' passwords.
- No LLM provider API key is committed to the repository. Use the key for your own
  OpenAI-compatible endpoint, supplied only through `.env` or the deployment secret
  store; the hermetic tests and CI need no provider secret.
- If you believe a credential has been exposed, rotate it and report it privately.
