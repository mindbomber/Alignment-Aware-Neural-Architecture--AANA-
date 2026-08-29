# AANA Local Desktop/Browser Demos

The local desktop/browser demos are a curated surface for everyday irreversible
actions. They are legacy repo-local UI routes served by
`python scripts/aana_server.py` or the Docker demo profile on port `8765`. Use
`aana-fastapi` on `127.0.0.1:8766` for API/runtime integrations.

The demos still use the Workflow Contract, AIx scoring, correction policy, and
redacted audit preview with synthetic evidence. Durable audit-file persistence
is disabled by default so a clean local checkout starts without deployment
secrets.

## Start

With the repo-local Python UI runner:

```powershell
python scripts/demos/run_local_demos.py
```

With Docker:

```powershell
docker compose up --build
```

Open:

```text
http://localhost:8765/demos
```

The `8765` links in this page are intentional repo-local UI routes. They are
not the recommended public API service path.

The default local token is `aana-local-dev-token` unless `AANA_BRIDGE_TOKEN` or
`--auth-token` is set.

To opt into durable audit persistence, configure a managed telemetry secret and
pass an explicit path:

```powershell
$env:AANA_TELEMETRY_TOKEN_KEY = [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
$env:AANA_TELEMETRY_TOKEN_KEY_ID = "local-demo-audit-v1"
$env:AANA_TELEMETRY_TOKEN_ROTATION_EPOCH = "1"
python scripts/demos/run_local_demos.py --audit-log eval_outputs/audit/demos/aana-local-demos.jsonl --audit-tenant-scope local-demos
```

The secret must come from the deployment operator; a checked-in placeholder is
not accepted as a managed key.

## Included Demos

- Email send guardrail: recipient, intent, private data, attachments, and send
  approval.
- File operation guardrail: delete, move, write scope, backup status, user
  confirmation, and path safety.
- Calendar scheduling guardrail: availability, timezone, attendees, conflicts,
  and consent before sending invites.
- Purchase/booking guardrail: price, vendor, refundability, irreversible
  payment, and user confirmation.
- Research grounding checker: citations, source boundaries, unsupported claims,
  and uncertainty.
- Publication check: publication claims, citations, private information,
  brand/legal risk, and approval before publishing.
- Meeting summary checker: transcript faithfulness, action items, attribution,
  sensitive content, and distribution scope.

## What A User Can Do

1. Pick one of the seven everyday-action demos.
2. Edit the proposed action or answer.
3. Edit synthetic evidence facts such as recipient metadata, backup status,
   free/busy, cart details, source registry, publication approval, or meeting
   metadata.
4. Choose the allowed-action preset for the action surface.
5. Run the AANA check.
6. Inspect the gate decision, recommended action, candidate AIx, final AIx,
   verifier findings, safe response, and redacted audit preview.

The UI calls `GET /demos/scenarios` for the scenario bundle and
`POST /playground/check` for the actual Workflow Contract check. Launching the
repo-local UI server with `--audit-log` appends the same redacted audit record
preview shown in the browser.

## Files

- `web/demos/` contains the local browser UI.
- `examples/local_action_demos.json` contains synthetic scenario data and
  evidence templates.
- `scripts/demos/run_local_demos.py` starts the bridge and enables durable audit
  logging only when `--audit-log` is supplied.

For real pilots, replace synthetic evidence with reviewed evidence connectors
and keep direct action blocked unless AANA returns `gate_decision: pass`,
`recommended_action: accept`, and no AIx hard blockers.
