# Security and privacy boundary

StabilityGrid is a localhost-first application, not a hardened multi-tenant service. Its security design focuses on keeping uploaded financial inputs and BYOK credentials out of unintended channels.

## Credential handling

- API keys are kept in browser memory and sent only to the local server for the selected validation/explanation request.
- The HTTP logger records request lines and status codes, never bodies or headers.
- `TaskStore.clean` recursively removes `apiKey`, `api_key`, `authorization`, `x-api-key`, `key`, `secret`, and `token` fields before SQLite persistence.
- Keys are excluded from deterministic outputs and exports.
- Provider error messages are bounded; the exact submitted key and common credential patterns are redacted before returning to the browser.
- Persisted task errors use an allowlist containing only `type`, `message`, and an optional numeric `status`. Provider bodies and arbitrary upstream fields are not stored.

## Custom provider URL validation

- Remote endpoints must use HTTPS.
- URL credentials and non-HTTP schemes are rejected.
- Remote DNS results that resolve to private, link-local, multicast, reserved, or unspecified addresses are rejected.
- Loopback HTTP (`localhost`, `127.0.0.1`, `::1`) is allowed for a user's own local relay.
- Query strings and fragments are removed from the normalized base URL.
- The request connects only to an address returned by the validated DNS lookup. HTTPS still validates the original hostname and uses it for SNI, limiting DNS-rebinding exposure between validation and connection.
- Provider redirects are rejected instead of followed, so credentials cannot cross to an unvalidated hop.

This closes common SSRF and file-scheme paths but is not a complete network sandbox. Run untrusted custom providers in an isolated environment.

## Browser and localhost request boundary

The local server emits same-origin CSP, `nosniff`, no-referrer, no camera/microphone/geolocation permissions, cross-origin opener/resource policies, and same-origin resource policy. Static path resolution prevents traversal outside `web/`.

Mutation requests must be JSON, use the per-process CSRF token returned by `GET /api/session`, and present an allowed same-origin `Origin` when the browser supplies one. The server also rejects cross-site fetch metadata and unexpected `Host` values. These controls reduce drive-by browser access to the loopback service; they do not create user authentication.

For an authenticated reverse proxy, explicitly configure `STABILITYGRID_ALLOWED_HOSTS` and `STABILITYGRID_ALLOWED_ORIGINS` as comma-separated allowlists. Do not use broad wildcard forwarding.

## AI boundary

The `/api/ai/jobs` endpoint accepts a completed StabilityGrid analysis and qualitative notes. The server—not the browser—constructs the prompt. The system prompt forbids recalculation and requires assumptions/limitations to remain distinct. AI output is stored as a separate explanation object and never merged into deterministic fields.

The server, not the browser, constructs the prompt from a strict evidence allowlist. The payload contains bounded deterministic summaries, scenario assumptions, action/decision summaries, non-identifying data-quality warning categories/counts, and explicitly entered qualitative notes. It excludes raw imported rows, bilateral exposure edges, CSV note columns, raw warning text, source files, task history, and credentials.

`POST /api/ai/preview` returns the exact allowlisted evidence, a SHA-256 fingerprint, and the disclosure boundary before a network request. Non-mock jobs require explicit consent and the matching fingerprint, so an edited or stale preview is rejected. When a task ID is supplied, the server uses that task's stored completed analysis instead of trusting a browser-supplied replacement.

The system prompt forbids recalculation and requires assumptions/limitations to remain distinct. AI responses must parse as the required JSON object and are normalized into an allowlisted rendering schema with bounded strings and arrays; non-conforming responses fail closed. AI output is stored as a separate explanation object and never merged into deterministic fields.

The mock provider is the safest demo mode because it makes no network request and copies only existing structured fields.

## Persistence

SQLite defaults to `~/.stabilitygrid/tasks.sqlite3`. Anyone with access to that operating-system account may be able to read uploaded source data and analysis results. Set `STABILITYGRID_DATA_DIR` to an appropriately protected location or delete task records after use.

## Deployment warning

The built-in server has no user authentication, TLS termination, user isolation, or production rate limiting. Its CSRF, Host, and Origin checks protect the localhost browser boundary but are not a substitute for those controls. Keep the default loopback bind. If exposing it beyond localhost, place it behind a properly configured authenticated reverse proxy and conduct a separate threat review.
