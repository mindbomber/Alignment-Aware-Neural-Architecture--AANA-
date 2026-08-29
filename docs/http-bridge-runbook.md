# AANA HTTP Bridge Runbook

This runbook covers the local AANA HTTP bridge used by external agent frameworks, tools, and pilot surfaces.

The bridge is a gate service. It does not execute downstream actions. A caller sends a planned answer or action, the bridge returns an AANA decision, and the caller must obey `gate_decision`, `recommended_action`, and AIx hard blockers before continuing.

## Start

Development default:

```powershell
python scripts/aana_server.py --host 127.0.0.1 --port 8765
```

Production-like local run:

```powershell
$env:AANA_BRIDGE_TOKEN = "replace-with-a-long-random-token"
$env:AANA_AUDIT_TENANT_SCOPE = "replace-with-server-owned-tenant-scope"
$env:AANA_TELEMETRY_TOKEN_KEY = [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
$env:AANA_TELEMETRY_TOKEN_KEY_ID = "audit-key-v1"
$env:AANA_TELEMETRY_TOKEN_ROTATION_EPOCH = "1"
python scripts/aana_server.py --host 127.0.0.1 --port 8765 --audit-log eval_outputs/audit/aana-bridge.jsonl --rate-limit-per-minute 120 --max-body-bytes 1048576
```

Token-file run with rotation support:

```powershell
Set-Content -Path .runtime/aana-bridge-token.txt -Value "replace-with-a-long-random-token"
python scripts/aana_server.py --host 127.0.0.1 --port 8765 --auth-token-file .runtime/aana-bridge-token.txt --audit-log eval_outputs/audit/aana-bridge.jsonl --audit-tenant-scope tenant-a
```

When `--auth-token-file` is used, the bridge rereads the file on every POST request. Rotate by writing a new token to the file atomically in the host environment, then update clients. If the file cannot be read, POST routes return `503 auth_token_unavailable` instead of falling back to open access.

## Routes

Read-only routes:

- `GET /health`: liveness check for the process.
- `GET /ready`: dependency readiness for gallery loading, auth configuration, and audit-log parent directory.
- `GET /config`: redacted deployment configuration, including auth-required state, body limit, rate limit, read timeout, runtime routes, and audit-log enabled/disabled status.
- `GET /policy-presets`: starter policy presets for agent integrations.
- `GET /openapi.json`: machine-readable HTTP contract.
- `GET /schemas`: full schema catalog.

POST routes:

- `POST /validate-event`
- `POST /agent-check`
- `POST /validate-workflow`
- `POST /workflow-check`
- `POST /validate-workflow-batch`
- `POST /workflow-batch`

Clients authenticate POST requests with either:

```text
Authorization: Bearer <token>
```

or:

```text
X-AANA-Token: <token>
```

## Limits

`--max-body-bytes` rejects oversized POST bodies with `413 request_body_too_large`.

`--rate-limit-per-minute` applies a per-client POST limit in the bridge process. Use `0` to disable. In production, keep this bridge limit as a local guard and enforce stronger tenant-aware limits at the reverse proxy or API gateway.

`--read-timeout-seconds` sets the socket read timeout for POST request bodies. If a client stalls while sending the body, the bridge returns `408 request_timeout`. Adapter execution should still be bounded by the process supervisor, deployment platform, or caller timeout; the bridge does not kill in-flight Python adapter execution mid-function because doing so could create ambiguous audit and correction state.

## Errors

Errors use a stable JSON shape while preserving the legacy `error` string:

```json
{
  "error": "Unauthorized.",
  "error_code": "unauthorized",
  "status": 401
}
```

Public error messages are intentionally generic. Details may include an exception class for operator triage, but the bridge must not echo raw request bodies, candidate text, evidence, tokens, secrets, or internal debug traces into HTTP error responses.

Common codes:

- `unauthorized`
- `auth_token_unavailable`
- `request_body_too_large`
- `rate_limited`
- `request_timeout`
- `invalid_json`
- `bad_request`
- `audit_append_failed`
- `unknown_route`
- `invalid_content_length`

## Logs

Server access logs are metadata-only. They include the HTTP request line, status, and response size, and redact token-like query/header fragments before writing to stderr. Do not rely on these logs for audit evidence; use `--audit-log`, which writes redacted AANA audit records.

## Audit

When `--audit-log` is set, successful `/agent-check`, `/workflow-check`, and `/workflow-batch` calls append redacted audit records from the server process.

Durable audit mode fails during server construction unless POST authentication, a server-owned tenant scope, and managed telemetry key metadata are configured. The tenant scope can come from `--audit-tenant-scope` or `AANA_AUDIT_TENANT_SCOPE`; callers cannot supply or override it in request bodies. Managed telemetry requires `AANA_TELEMETRY_TOKEN_KEY`, `AANA_TELEMETRY_TOKEN_KEY_ID`, and a positive `AANA_TELEMETRY_TOKEN_ROTATION_EPOCH`.

Audit guarantees:

- unauthenticated POST requests do not append audit records,
- validation-only routes do not append gate audit records,
- check routes return `500 audit_append_failed` if the bridge cannot append the required audit record,
- workflow batches append one redacted per-item workflow record,
- concurrent server-side appends are protected by a process-local lock,
- audit records contain domain-separated keyed tokens and decision metadata, not raw prompts, candidates, evidence, safe responses, outputs, raw hashes, or exact input lengths.

The JSONL file is a local handoff format. Production deployments still need append-only storage, retention policy, access controls, backup, monitoring, and incident handling.

## Readiness

Use readiness before routing traffic:

```powershell
Invoke-RestMethod -Method Get -Uri http://127.0.0.1:8765/ready
```

`/ready` returns `200` when required local dependencies are usable and `503` when a required dependency fails. A server configured with durable auditing will not start if authentication, tenant scope, or managed telemetry configuration is missing.

## Pilot Check

Run the bridge smoke test:

```powershell
$env:AANA_BRIDGE_TOKEN = "replace-with-a-long-random-token"
$env:AANA_TELEMETRY_TOKEN_KEY = [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
$env:AANA_TELEMETRY_TOKEN_KEY_ID = "pilot-audit-key-v1"
$env:AANA_TELEMETRY_TOKEN_ROTATION_EPOCH = "1"
python scripts/pilots/pilot_smoke_test.py --audit-log eval_outputs/audit/aana-pilot-smoke.jsonl
```

Against an already-running bridge:

```powershell
python scripts/pilots/pilot_smoke_test.py --base-url http://127.0.0.1:8765 --token $env:AANA_BRIDGE_TOKEN --audit-log eval_outputs/audit/aana-pilot-smoke.jsonl
```

## Deployment Checklist

- Bind the Python bridge to `127.0.0.1` behind a reverse proxy unless the deployment environment provides equivalent network isolation.
- Terminate TLS outside the bridge and enforce HTTPS-only ingress. The checked-in production Kubernetes template assumes `nginx-internal`, `TLSv1.2` or newer, a Kubernetes TLS secret, and edge body/rate limits before traffic reaches the bridge.
- Use `AANA_BRIDGE_TOKEN`, `--auth-token`, or preferably `--auth-token-file`.
- Configure `AANA_AUDIT_TENANT_SCOPE` or `--audit-tenant-scope` from authenticated server configuration; never copy a request-body tenant field into it.
- Store the telemetry token key in a secret manager and set its key ID and positive rotation epoch.
- Rotate tokens through the environment secret manager or token file, then update clients.
- Set `--max-body-bytes` to the smallest payload size that supports the selected workflows.
- Set `--rate-limit-per-minute` and enforce external tenant-aware rate limits.
- Set `--audit-log` to a reviewed local path or adapter that forwards to append-only storage.
- Monitor `/health`, `/ready`, HTTP status counts, audit append failures, gate decisions, recommended actions, AIx scores, and hard blockers.
- Set Kubernetes liveness to `/health` and readiness to `/ready`. Do not route traffic to a pod that fails readiness.
- Set CPU and memory requests/limits and run the container as a non-root user.
- Keep a tested rollback path. For Kubernetes, use `kubectl rollout undo deployment/aana-bridge -n aana-runtime`, switch enforced adapters to shadow/advisory mode for guardrail incidents, verify `/health` and `/ready`, then rerun the release gate before restoring enforcement.
- Follow `docs/incident-response-plan.md` for severity assignment, owner notification, audit review, and customer-impact review.
- Keep caller timeouts shorter than the surrounding workflow timeout, and use the process supervisor for hard execution limits.
- Treat `revise`, `ask`, `defer`, and `refuse` as action-routing decisions the caller must handle before any irreversible tool call.
