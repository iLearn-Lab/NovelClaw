# NovelClaw operational contract

NovelClaw exposes two process checks for local and container deployments.

- `/healthz` is the liveness probe and keeps the small `{ "ok": true }` response.
- `/readyz` checks database connectivity and returns `503` when the application cannot serve requests safely.

Every HTTP response receives an `X-Request-ID` header. A valid caller-provided
ID is preserved for log correlation. Unsafe or oversized IDs are replaced with
a generated value. The ID is also available as `request.state.request_id` to
future request logging and tracing hooks.

The middleware adds baseline headers that are safe for the existing workspace.

- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: SAMEORIGIN`
- `Referrer-Policy: same-origin`
- `Permissions-Policy: camera=(), microphone=(), geolocation=()`

The implementation leaves content security policy configuration to the
deployment layer because the current workspace uses inline scripts.
