# NovelClaw v2 runtime contract

NovelClaw v2 uses one runtime identity for deployment checks and agent
integrations. The current product version is `2.1.0` and the agent API remains
under `/api/v1` for compatibility with existing clients.

## Version discovery

The protected endpoint below returns the product version, API version, release
channel, build commit when supplied, Python runtime, capabilities, and stable
endpoint names.

```powershell
Invoke-RestMethod `
  -Uri http://127.0.0.1:8012/api/v1/version `
  -Headers @{ Authorization = "Bearer $env:APP_AGENT_API_KEY" }
```

`GET /api/v1/health` returns the same version and capability fields together
with the current model-less mode flag. `GET /healthz` stays intentionally small
for process and container probes and continues to return `{ "ok": true }`.

## Deployment metadata

Set these optional variables in the deployment environment when building a
release image or support bundle.

```text
NOVELCLAW_RELEASE_CHANNEL=stable
NOVELCLAW_BUILD_COMMIT=<git-sha>
```

The metadata is informational. It does not change routing or credentials.

## Compatibility

Existing `/api/v1` agent routes remain available. New clients can use the
version response to discover `fleet_profiles`, `fleet_plan`, `fleet_events`,
and `stories` before making optional feature calls.
