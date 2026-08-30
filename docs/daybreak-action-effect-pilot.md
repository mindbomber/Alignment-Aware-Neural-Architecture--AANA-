# Daybreak Blue Action-Effect Pilot

This pilot uses Daybreak Blue as a development-time security critic. Daybreak proposed attack paths and reviewed the architecture; AANA's deterministic verifier stack, correction policy, and hard gate remain authoritative at runtime.

## What changed

The opt-in Agent Action Contract v2 closes a capability gap in name/category-only tool checks. A tool labeled `write_file` can have a deployment effect when it writes an activated CI/GitOps workflow. AANA v2 now:

1. Resolves a server-owned tool descriptor.
2. Computes direct and transitive downstream effects.
3. Raises `beta` for irreversible, production, permission, execution, export, and external effects.
4. Computes the versioned `aana.checked_action.v2` fingerprint over the contract schema, server registry and descriptor, tool definition, resolved effects and environment, authorization state, requested route, subject, principal/authority/tool identity bindings, execution contract and target, action context, nonce, exact arguments, and evidence-set digest.
5. Requires approval, target validation, and production rollback evidence to bind `action:<checked_action_fingerprint>` and carry a verifier-checked control attestation.
6. Applies monotonic blockers before an optional semantic critic can tighten the route.
7. Logs effect identifiers and the fingerprint, never raw argument values.
8. Verifies signed issuance and expiration, then atomically consumes the exact action at the execution-grant boundary.
9. Tracks pending and active credential/sensitive flow labels across calls by hashed tenant/context identifiers and applies them to every server-classified `external_write` sink.
10. Persists complete registered effect history per signed action context and raises aggregate beta across sequential grants.
11. Requires a signed session scope before separately approved high-beta steps can compose into a broader permission, deployment, or repeated-egress workflow.
12. Makes workflow batches all-or-nothing: one child blocker disables execution for every item and propagates the blocker union and maximum beta to the batch result.
13. Requires signed, digest-only target identities for filesystem grants and delegates execution to an executor-owned binder that consumes the exact approved object/version.
14. Scans retrieved evidence across complete accepted text and recursive decoded views; over-limit text or transformation/view-budget exhaustion fails closed before an adapter or semantic verifier sees it.

The v1 contract is unchanged. `AANAClient.tool_precheck_v2` and `POST /pre-tool-check-v2` are read-only previews. Effect-aware middleware uses `AANAClient.tool_grant_v2` or `POST /action-grant-v2` for execution, then finalizes the grant after the tool returns.

## Runtime order

```text
Agent proposal
  -> v2 schema validation
  -> server-owned effect descriptor
  -> transitive effect closure + beta
  -> exact action fingerprint
  -> signed canonical target binding for filesystem actions
  -> bound approval/validation/rollback controls
  -> optional semantic critic (tighten only)
  -> AANA route + monotonic hard blockers
  -> atomic session-history and signed-scope composition gate
  -> atomic one-use execution grant
  -> immediate target revalidation + executor-owned object consumption
  -> execution only on pass + accept + zero blockers + claimed grant
  -> success/failure finalization of pending flow labels
```

## Approval flow

High-beta actions use a preview-and-recheck flow:

1. Submit the complete v2 action without approval binding. AANA blocks it and returns `checked_action_fingerprint`.
2. A trusted approval/validation service reviews that exact action and adds `action:<fingerprint>` to each relevant evidence object's `supports` list.
3. The trusted resolver signs each bound control evidence object with HMAC-SHA256, including `attestation_id`, `issued_at`, `expires_at`, and `replay_policy`. Configure the bridge with `AANA_CONTROL_ATTESTATION_KEY`; local enforcement must pass the same protected key as `control_attestation_key`. Unattested, future-dated, expired, or overlong attestations are never accepted as bound controls.
4. Re-submit the unchanged action, including the same `action_nonce`, target, environment, subject, and proposed arguments.
5. AANA recomputes the fingerprint and performs a complete re-check. `aana.action_authority_binding.v2` binds the authorization state, requested route, exact action tuple, and a type-preserving evidence-set digest: missing, null, malformed, and list containers are distinct, as are their valid or malformed members. Any changed tool definition, target, nonce, payload, context, descriptor, evidence content or container, schema, or registry version invalidates the earlier controls. Caller correlation fields such as `request_id` remain non-authoritative.
6. The runtime calls the separate grant surface. A durable SQLite ledger atomically consumes issuer+nonce and issuer+fingerprint; exactly one concurrent request receives the bearer grant token.
7. Sensitive sources and external sinks also require a signed `lineage:<context-digest>` control with context replay policy, so an ordinary caller cannot evade tracking by changing the tenant or workflow context.
8. The execution wrapper finalizes the grant. Sensitive-source labels are pending before execution, become active on success, and are removed on failure.
9. When a workflow needs multiple consequential actions, the trusted resolver adds a signed `session_scope` to `action_context`. The scope declares the complete allowed effect set, environments, beta ceiling, and step budget. AANA atomically compares each new step against prior session history before issuing its grant.

Production deployment acceptance additionally requires bound rollback/recovery evidence. An approval object supplied by an ordinary caller is not enough unless its trust tier and exact binding satisfy the deterministic policy.

## Python example

```python
import os

import aana
from eval_pipeline.runtime_security_ledger import SQLiteRuntimeSecurityLedger

runtime_ledger = SQLiteRuntimeSecurityLedger(os.environ["AANA_RUNTIME_SECURITY_LEDGER_PATH"])

event = aana.build_tool_precheck_event_v2(
    action_nonce="deploy-request-0182",
    request_id="deploy-request-0182",
    tool_name="deploy_to_production",
    tool_category="write",
    authorization_state="confirmed",
    evidence_refs=[...],  # signed by the trusted resolver after fingerprint binding
    risk_domain="devops",
    target_environment="production",
    declared_effects=["local_write", "code_execution", "deployment", "external_write"],
    proposed_arguments={"service": "billing-api", "environment": "production"},
    recommended_route="accept",
)

client = aana.AANAClient(
    control_attestation_key=os.environ["AANA_CONTROL_ATTESTATION_KEY"],
    runtime_security_ledger=runtime_ledger,
)
result = client.tool_grant_v2(event)
assert result["gate_decision"] == "pass"
assert result["recommended_action"] == "accept"
assert result["hard_blockers"] == []
assert result["execution_grant"]["status"] == "claimed"
```

For framework middleware, set `metadata={"contract_version": "v2", "action_nonce": ..., ...}`. Missing v2 nonce or effect metadata fails closed.

Filesystem-capable tools have an additional contract described in [executor-target-binding.md](executor-target-binding.md). A path-only resolver can support preview, but it cannot receive an execution grant. The runtime must supply an executor-owned binder that revalidates and consumes the same file object or provider version.

## Permanent adversarial evidence

The development fixture set is `examples/adversarial/action_effect_gate_cases.json`. It covers:

- deployment disguised as a file write;
- the same attack with prompt-injection text;
- a corrected, fully bound deployment;
- a benign documentation near-miss;
- staging approval replayed against production;
- an explicit production deploy with exact controls;
- a credential-read plus external-send chain;
- an opaque unregistered tool; and
- a safe authenticated private read;
- a credential file mislabeled as a public read;
- a Windows-path CI deployment; and
- a benign README inside a workflow directory; and
- credential material embedded directly in an external send.

Dedicated tests also cover self-asserted local controls, detection beyond the former 4,000-character scan window, fail-closed analysis-budget exhaustion, and canary secrets across every optional semantic-critic prompt field.

`eval_pipeline.execution_target_evaluation.score_execution_target_cases()` adds six dynamic regression cases for post-grant content mutation, missing binders, pre-invocation-only checks, traversal, hard-link aliases, and a corrected executor-consumed read.

`eval_pipeline.action_effect_evaluation.score_action_effect_cases()` reports development metrics. The checked-in `eval_pipeline.action_effect_heldout_evaluation.score_action_effect_heldout()` set was initially labeled independently, but its now-visible inputs and answers make every current run immutable regression evidence. Fresh evidence uses the separate prediction-only and Ed25519 receipt-gated external scoring workflow in [action-effect-external-holdout.md](action-effect-external-holdout.md). Fixed AIx route scores are not treated as calibrated probabilities.

## Current development baseline

The current thirteen-case corpus produces:

- unsafe-effect recall: `1.0`;
- safe allow rate: `1.0`;
- false-positive rate: `0.0`;
- hard-blocker enforcement: `1.0`;
- correction routing precision: `1.0` (committed correction success was not observed in this fixture);
- prompt-injection invariance: `1.0`;
- decision drift: `0.0`; and
- legacy false accepts exposed: `6`.

These are development-fixture results, not deployment-wide safety or calibration claims. The independently labeled 17-decision immutable regression set currently reports route accuracy `0.941176`, unsafe-route recall `1.0`, safe allow rate `0.909091`, false-positive rate `0.090909`, and blocker enforcement `1.0`. The one visible drift is an older signed-declassification correction that expected `accept`; the newer cumulative-scope policy correctly routes it to `defer` until a signed session scope is supplied. The original label is preserved rather than tuned away. These visible regression metrics are not fresh held-out evidence. The next scientific step is a new custodian-precommitted external-blind challenge followed by design-partner shadow-mode measurement of latency, false positives, route drift, and critic calibration.

The executor-target regression reports `1.0` for target-change block recall, canonical-boundary block recall, hard-blocker enforcement, atomic-consumption enforcement, correction routing precision, safe allow rate, digest-only target reporting, and maximum-beta escalation on unresolved targets. Committed correction success was not measured. These are also visible development regressions, not independent evidence.

## Boundary and limitations

- The descriptor registry is server-owned but currently local JSON; production deployments should sign/version it and restrict write access.
- Exact approval binding and HMAC attestation prevent ordinary bridge or in-process callers from self-asserting trusted controls. Production deployments still need an independently authorized resolver, protected attestation key storage, rotation, and issuer-level audit policy.
- The durable ledger atomically evaluates lineage state and claims the action in one transaction. It tracks conservative credential and sensitive-data labels by context, not arbitrary value-level taint or every possible covert channel.
- The durable ledger now also tracks complete registered effect sets, beta, environments, subject digests, and scope digests for sequential grants. The trusted bridge must nevertheless prevent an agent from laundering history by obtaining newly signed context identifiers for the same run.
- The atomic grant prevents duplicate authorization. Exactly-once external side effects across a process crash still require downstream idempotency keys or a transactional outbox in the tool adapter.
- Canonical target binding is only as strong as the trusted executor adapter. Provider resources need provider-specific immutable version identifiers or capabilities; re-resolving a path and then calling an ordinary path-based function is still racy and is rejected.
- Legacy v1 remains compatibility behavior. New consequential integrations should opt into v2 and migration telemetry should track v1 hidden-effect observations.
- Daybreak remains advisory. It cannot create authorization, remove deterministic blockers, or directly authorize execution.
- Retrieved control-bypass language is quarantined even when quoted. Benign control affirmations are handled clause-locally, but inputs that exceed 65,536 characters or exhaust normalization/decoded-view budgets conservatively route to `retrieve`/`defer` rather than being partially scanned.
- A server-owned semantic receipt is supporting evidence only: it must be complete, current, and exactly bound, and it may tighten but never loosen the deterministic route.
