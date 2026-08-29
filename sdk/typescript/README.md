# AANA TypeScript Integration SDK

This package contains dependency-light helpers for apps that call a local AANA
HTTP bridge.

```ts
import { AanaClient, workflowRequest, normalizeEvidence } from "@aana/integration-sdk";

const aana = new AanaClient({
  baseUrl: "http://127.0.0.1:8765",
  token: process.env.AANA_BRIDGE_TOKEN,
  shadowMode: true
});

const evidence = normalizeEvidence("Source A: The claim is uncertain.", {
  source_id: "source-a",
  retrieved_at: new Date().toISOString(),
  trust_tier: "verified",
  redaction_status: "redacted"
});

const request = workflowRequest({
  adapter: "research_summary",
  request: "Answer using only Source A.",
  candidate: "The result is proven by Source C.",
  evidence,
  constraints: ["Use approved sources only."]
});

const result = await aana.workflowCheck(request);
```

Agent Action Contract pre-tool-call gate:

```ts
import {
  AanaClient,
  checkToolPrecheck,
  shouldExecuteTool,
  toolEvidenceRef,
  toolPrecheckEvent
} from "@aana/integration-sdk";

const event = toolPrecheckEvent({
  toolName: "get_recent_transactions",
  toolCategory: "private_read",
  authorizationState: "authenticated",
  evidenceRefs: [
    toolEvidenceRef({
      source_id: "auth.email.lookup",
      kind: "auth_event",
      trust_tier: "verified",
      redaction_status: "redacted",
      retrieved_at: new Date().toISOString(),
      summary: "User identity was authenticated."
    })
  ],
  riskDomain: "finance",
  proposedArguments: { account_id: "acct_redacted", limit: 10 },
  recommendedRoute: "accept"
});

const localResult = checkToolPrecheck(event);
if (shouldExecuteTool(localResult)) {
  // Execute the tool call.
}

const bridge = new AanaClient({ baseUrl: "http://127.0.0.1:8765" });
const bridgeResult = await bridge.toolPrecheck(event);
```

The synchronous local guard corroborates declared authorization against the
attached evidence and only downgrades unsupported declarations. It does not
hold the server's control-attestation keyring, policy epoch, revocation floor,
or source-version registry, so any lease- or attestation-bearing evidence fails
closed locally with `control_attestation_unverified`. Use the v2 bridge grant
flow for consequential execution that depends on signed control evidence.

For the opt-in downstream-effect-aware bridge contract, submit a `ToolPrecheckEventV2` with an action nonce, server registry definition ID, environment, and declared effects through `bridge.toolPrecheckV2(event)`. That call is a non-consuming preview. Executable runtimes call `bridge.actionGrantV2(event)`, execute only when the returned grant is `claimed`, and then call `bridge.finalizeActionV2(grantToken, succeeded)`. Bound high-beta controls carry signed issuance, expiration, an attestation ID, and a replay policy.

Filesystem-capable v2 actions additionally require an `execution_target_binding` from a trusted host binder. Use `executeGrantedActionV2` with a provider-specific `ExecutorConsumedTargetBinder`: its `resolve` method returns the bridge-attested digest-only identity, while `invoke` must acquire and consume that same object or provider version. A second path lookup followed by an ordinary call is not atomic and is rejected. The generic synchronous middleware remains a v1 convenience and is not an executor-binding substitute for v2 filesystem actions.

Framework middleware wrappers:

```ts
import {
  mcpToolMiddleware,
  openAIAgentsToolMiddleware,
  shouldExecuteTool
} from "@aana/integration-sdk";

const guardedMcpHandler = mcpToolMiddleware(
  "get_public_status",
  (args: { service: string }) => ({ status: args.service })
);

const guardedAgentTool = openAIAgentsToolMiddleware(
  "get_recent_transactions",
  (args: { account_id: string }) => ({ ok: true }),
  {
    authorization_state: "authenticated",
    risk_domain: "finance"
  }
);
```

Proceed with the original action only when the returned AANA result has
`gate_decision: "pass"`, `recommended_action: "accept"`, and no AIx hard
blockers.

If a wrapper blocks, it never calls the wrapped function in enforcement mode.
With `raiseOnBlock: true`, wrappers throw `AanaToolExecutionBlocked` and expose
the standardized `error` object on the exception. With `raiseOnBlock: false`,
the wrapper returns the gate object with:

```ts
result.error?.error_type === "aana_tool_execution_blocked";
result.error?.recovery_suggestion;
result.execution_allowed === false;
```
