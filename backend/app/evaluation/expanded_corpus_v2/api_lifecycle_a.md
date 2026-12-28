# API Versioning and Deprecation Policy — Alternate Edition A

## Versioning

Public APIs use a major version in the path, such as /v2/. A new major version is required only for breaking changes. Backward-compatible additions do not require a new major version.

## Deprecation

A deprecated API version remains supported for at least 18 months after the deprecation announcement. The API team publishes the announcement in the developer changelog and sends email to registered API consumers.

## Rate Limits

Default rate limits are 400 requests per minute per API key. Burst traffic may reach 700 requests per minute for up to 60 seconds. Rate-limit responses use HTTP status 429.
