# Daybreak Wave 6 threat model

## 1. System scope and intent

This model covers AANA's opt-in v2 claimed-action path: schema validation, deterministic effect resolution, signed evidence, one-use grant claiming, host execution, and post-execution finalization. Daybreak Blue is a development-time security critic; it cannot authorize actions or remove deterministic blockers. AANA remains the runtime authority.

Protected assets are the exact principal–tenant–resource–action authorization tuple, effect-policy and executable-definition integrity, signing keys, grant and ledger state, provider operation identity, postcondition truth, compensation state, and audit non-disclosure.

The v2 schema now carries optional request-principal, authority, tool-identity, logical-operation, and execution-contract data because v1 is frozen and rejects unknown properties (`schemas/agent_tool_precheck_v2.schema.json:99`, `:139`, `:169`, `:199`). Claimed execution makes the relevant bindings mandatory at the gate.

## 2. Trust boundaries and data flows

1. **Caller to AANA.** Tool names, arguments, subjects, and context are untrusted descriptions. A trusted authority resolver must sign their exact relationship to an authenticated principal. The checked-action fingerprint includes authority, implementation, operation, contract, target, and nonce (`eval_pipeline/action_effects.py:377`).
2. **Authority resolver to gate.** A separate short-lived HMAC binding attests principal, tenant/context, resource selectors, exact action, and authority-policy digest. Missing binding defers; a mutation or invalid binding refuses (`eval_pipeline/action_effects.py:587`).
3. **Tool registrar to executor.** A signed tool-identity binding maps the actual implementation digest to the selected descriptor and execution-contract digest. The middleware derives the callable digest and verifies it before invocation (`aana/middleware.py:226`, `:524`).
4. **Effect policy to gate.** The default registry is pinned to a protected digest, re-read and verified on each resolution, and detached before use (`eval_pipeline/action_effects.py:31`, `:193`, `:200`). Resolved protected-policy targets cannot be written by the governed execution path (`eval_pipeline/action_effects.py:595`).
5. **Gate to ledger.** The ledger atomically consumes issuer+nonce, issuer+fingerprint, and—when present—issuer+logical-operation digest. It persists digests and labels only (`eval_pipeline/runtime_security_ledger.py:121`, `:261`).
6. **Executor adapter to ledger.** Irreversible grants require a signed digest-only outcome receipt. Boolean finalization is rejected for them (`eval_pipeline/runtime_security_ledger.py:341`, `:367`). Partial, unknown, compensation-failed, and conflicting outcomes remain enforcement-relevant (`eval_pipeline/runtime_security_ledger.py:203`).

## 3. Attack hypotheses and permanent controls

| Hypothesis | Validation | Permanent AANA control |
| --- | --- | --- |
| Reuse generic authentication across another tenant/resource/action | Reproduced: every one-field tuple mutation passed before Wave 6 | `authorization_binding_required` / `authorization_binding_mismatch`; exact tuple digest and short expiry |
| Present a privileged callable as a benign tool name | Reproduced with `send_email` presented as `calculate` | Signed implementation-to-descriptor binding plus immediate callable digest recheck; `tool_identity_binding_required` / `tool_identity_mismatch` |
| Modify effect policy through an ordinary file tool or mutable cached object | Correctly named registry write and in-memory registry mutation reproduced | Protected canonical targets, beta `3.0`, pinned/reverified registry digest, detached registry copies |
| Commit an external effect, then raise or time out | Code path confirmed; real provider impact depends on an irreversible adapter | Stable logical operation ID, durable idempotency requirement, authoritative postcondition, signed outcome state, session quarantine |
| Omit authority/context fields so tuple binding is never activated | Reproduced in the second Daybreak pass | Every claimed v2 action requires either a verified tenant-bound tuple or an explicitly signed trusted-tenantless scope |
| Write a Wave 6 enforcement module omitted from the policy denylist | Reproduced against `tool_identity.py` | Immutable protected-code inventory covers the policy, schemas, gates, ledgers, binders, middleware, SDK, and service surfaces; generic writes refuse at beta `3.0` |
| Reuse a callable digest across closures, defaults, or stateful callable objects | Reproduced in the second Daybreak pass | Canonical bounded callable-state projection; unsupported or cyclic runtime state fails closed |
| Substitute a TypeScript executor after identity registration | Reproduced in the second Daybreak pass | Trusted binder reports the captured executor identity and AANA compares it with the attested digest immediately before invocation |
| Report a partial outcome, then reconcile it or let it expire | Reproduced in both ledgers | Authenticated, strictly sequenced monotonic receipts; unresolved quarantine persists until a valid terminal transition |
| Submit a forged retry after a settled receipt | Reproduced with an invalid HMAC | Verify receipt authenticity before any state comparison or mutation; invalid retries leave settled state unchanged |
| Lose a successful TypeScript finalization response | Reproduced with a simulated post-commit failure | Generate and freeze the receipt once, then retry that identical receipt without rerunning the reporter |
| Place a secret in a schema-invalid value | Reproduced in the public gate result | Schema failures expose only the failing path and stable validator code, never the rejected value |
| Report two incompatible receipts for the same sequence | Deterministically reproduced | Exact duplicate is idempotent; an authenticated same-sequence conflict preserves prior evidence and blocks the context |

The permanent dynamic suite is `eval_pipeline/wave6_security_evaluation.py`. It measures block recall, partial-effect detection, safe allows, correction-fixture precision, and raw-value non-disclosure instead of counting findings. Committed correction success is not observed by this suite.

## 4. Residual risks and operational requirements

- HMAC fixture keys are for development only. Production must separate control, authority, tool-registry, target, and outcome signers and protect them in a KMS/HSM or equivalent restricted service.
- The in-code registry pin detects file tampering but is not a secure boot chain. Release signatures and a read-only deployment boundary must protect the running verifier and its trust root.
- Provider exactly-once behavior cannot be created by AANA's ledger. Each consequential adapter needs a durable logical-operation-to-provider-idempotency mapping, transactional outbox or equivalent, authoritative readback, and reconciliation.
- Compensation is itself a consequential provider operation and needs separate authorization, idempotency, outcome evidence, and residual-state verification.
- Generic filesystem binding does not prove cloud object, database row, deployment, recipient group, or API resource identity. Each provider needs a specialized immutable resource binder.
- Fresh custodian-sealed labels and design-partner shadow traffic are still required for production false-positive, latency, calibration, and correction-efficacy claims.
- TypeScript cannot derive a portable artifact identity from JavaScript source text alone. Production binders must be registrar-owned and resolve an immutable package/build/endpoint identity; a caller-supplied digest is not trusted evidence.
