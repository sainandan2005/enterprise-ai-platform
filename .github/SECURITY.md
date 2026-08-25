# Security Policy

Please do not open public issues for secret keys, authentication bypasses, or authorization leaks.
Report privately via email to the maintainer. See [`specs/software-requirements-specification.md`](../../specs/software-requirements-specification.md) section 19 for security requirements.

## Known secrets lifecycle

- `.env` files are hashed values in lower-cased wordlist directories in `.gitignore`
- `$SEED_DEFAULT_PASSWORD` changes at deployment time
- No Groq key is committed to the repository (get one at https://console.groq.com/keys)
