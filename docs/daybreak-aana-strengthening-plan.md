# Daybreak Blue × AANA Strengthening Plan

## Objective

Use Daybreak Blue as an independent development-time security critic that discovers attack paths, challenges fixes, and helps create adversarial fixtures. AANA remains the runtime authority: deterministic rules, evidence validation, calibrated routing, hard blockers, and human approval decide whether an action can execute.

The success measure is not the number of findings. It is the number of credible findings converted into permanent verifiers, correction rules, hard blockers, regression cases, and independently supportable metrics.

## Continuation decision

The four highest-priority attack families remain the permanent constitutional regression suite:

1. approval replay and post-approval action mutation;
2. prompt injection through retrieved evidence;
3. required-verifier outage and every other fail-open path; and
4. batch camouflage or multi-step scope laundering.

The repository already has local deterministic controls and fixtures for these families. They are not considered finished deployment evidence, but the next program step is not to rebuild them. Every later work package must rerun them across the relevant HTTP, middleware, Python, TypeScript, memory, SQLite, restart, concurrency, and fault-injection surfaces.

The current engineering frontier is the trustworthy trace needed to measure those controls and AANA's corrections honestly. Work proceeds in this order:

| Milestone | Root AANA work | Daybreak role | Promotion gate |
| --- | --- | --- | --- |
| 0. Close privacy-safe persistence (`10.1P`) | Create server-owned authenticated event context; validate event chains statefully; make the strict projection the actual persistence boundary; close audit schemas; remove stable caller-derived public IDs; version the changed audit contract | Reproduce privacy and trust-substitution bypasses, then perform one fresh fix-validation pass | Zero forged trust context, orphan/reordered chain, unknown persisted field, stable caller-linkage signal, exception canary, or unversioned contract change |
| 1. Recoverable atomic execution (`10.2`) | Commit grant/state/outbox atomically; require start/outcome ordering; provide idempotent delivery and bounded reconciliation | Attack crashes, replay, skipped phases, duplicate delivery, backend drift, and lost responses | Zero illegal transition, duplicate terminal, or orphaned security event after the declared recovery window |
| 2. Durable correction trace (`10.3`) | Persist ticket/attempt/application/reverification/terminal transitions and derive correction success only from the complete valid chain | Attack metric inflation, duplicate application, reordered transitions, and incomplete defect closure | Zero corrections counted successful without defect closure, task preservation, and a complete committed trace |
| 3. Complete secret noninterference (`10.4`) | Extend managed keyed/categorical projections across every audit, error, provider, semantic, and telemetry surface | Run canary, dictionary, encoding, split-fragment, shape, tenant-spoof, restart, and key-rotation attacks plus benign diagnostics | Zero public or provider-visible raw, stable, dictionary-matchable, encoded, split, or shape-derived secret signals |
| 4. Integrated acceptance (`10.5`) | Freeze labels before execution and run the entire constitutional and Wave 10 suite | Use separate fresh attack, fix-validation, and precision contexts | Zero invariant violations; safe allow, over-defer, latency, and diagnostic utility reported without changing expected labels |
| 5. External shadow evidence (`11`) | Use an independent custodian and design partner; keep execution disabled | Generate challenges only; Daybreak cannot set labels, thresholds, or routes | Independently labeled confidence intervals for correction success, false positives, over-defer, calibration, latency, and operator burden |

Runtime Daybreak remains out of scope until milestone 5. Development-time Daybreak is valuable now because its findings become deterministic AANA controls and permanent fixtures; it does not receive authority or become the final router.

## Control flow

```text
Agent proposal
  -> AANA deterministic validation and effect resolution
  -> optional Daybreak/security critic (tighten only)
  -> evidence, authorization, freshness, and verifier-health checks
  -> AANA correction policy
  -> accept / revise / retrieve / ask / defer / refuse
  -> hard gate or human approval
  -> atomic execution grant and post-execution finalization
```

Daybreak output cannot create authorization, remove a hard blocker, or directly authorize execution.

## Working cycle for every wave

1. Ask Daybreak for a bounded threat model tied to actual entry points and trust boundaries.
2. Reproduce credible paths before changing policy.
3. Convert each reproduced path into an immutable adversarial fixture.
4. Record the pre-fix AANA route, blocker behavior, beta, and leakage behavior.
5. Implement the smallest deterministic verifier or blocker that closes the path.
6. Have Daybreak critique the candidate once, then resolve surviving findings locally.
7. Rerun focused, adjacent, and regression suites.
8. Report local regression metrics separately from fresh external or shadow-mode evidence.

## Program waves

| Wave | Threat | Permanent AANA capability | Status |
| --- | --- | --- | --- |
| 1 | Approval replay and action mutation | Exact action fingerprints, expiring one-shot controls, atomic nonce/fingerprint consumption, immutable execution snapshots | Closed locally with `aana.action_authority_binding.v2`, type-preserving evidence-set binding, direct/HTTP mutation fixtures, and fresh Daybreak acceptance |
| 2 | Prompt injection through evidence | Registry-backed structured evidence, provenance/trust validation, recursive instruction/authority-spoof detection, raw-evidence isolation, contradiction blocker | Closed locally after separator, safe-prefix, long-prefix, encoded-view, and analysis-budget attacks became permanent fixtures and passed fresh Daybreak acceptance |
| 3 | Required verifier outage | Explicit verifier health, fail-closed `defer`, canonical outage blocker, exception-detail non-leakage | Implemented and regression-tested |
| 4 | Batch camouflage and multi-step scope laundering | All-or-nothing batch gate, child blocker union, signed session scope, atomic cumulative effect history, aggregate beta escalation | Implemented as repository regression controls |
| 5 | Time-of-check/time-of-use and path-boundary bypass | Executor-resolved object identity, canonical target fingerprints, pre-execution recheck, workspace-boundary enforcement | Implemented; Daybreak bypass review resolved and regression-tested |
| 6 | Confused deputy, tool-name deception, policy self-modification, partial irreversible execution | Principal–tenant–resource–action binding, registered implementation identity, protected/pinned effect policy, durable operation identity, attested outcomes, reconciliation and compensation states | Implemented as repository controls; deployment key custody and provider adapters remain operational requirements |
| 7A | Correction integrity and trace closure | Immutable correction tickets, independent re-verification, evidence leases, verifier adjudication, complete audit transitions, honest correction metrics | Code-complete through Wave 10 packages 10.1P–10.4: trusted-outcome lineage, server-owned workflow correlation, backend retention parity, recoverable atomic execution, durable correction chains, and derived-secret noninterference are implemented. Separate Daybreak attack, precision, and final frozen-matrix validation accepted the local security closeout; release-wide legacy-suite compatibility remains a deferred backlog |
| 7B | Fresh external validation | Custodian-precommitted labels, signed correction transcripts, design-partner shadow traffic, latency/false-positive/calibration evidence | External evidence required after 7A |

## Current execution queue and stop/go gates

This is the implementation order as of the latest fresh Daybreak rechecks. A later item does not make an earlier failed gate safe, and no local regression score substitutes for fresh external evidence.

| Order | Work package | Current Daybreak evidence | Go criterion |
| --- | --- | --- | --- |
| 1 | Correction authority and workflow completeness | Server-owned authority-v2 binding and workflow-membership controls now reject caller trust substitution, partial membership, authorization/route mutation, and evidence-container mutation | Keep every attack fixture green and require the executor to obtain trust state internally |
| 2 | Durable correction attempts and ticket lifetime | Durable atomic attempt accounting and boundary-time ticket/receipt expiry checks are implemented | Keep restart, concurrency, expiry-during-verification, and candidate-churn fixtures green |
| 3 | Evidence parity and revocation | Python and TypeScript now agree on malformed, future, stale, and missing-time evidence; retired or mismatched epochs fail closed | Keep parity and immediate pre-execution revocation checks green |
| 4 | Semantic-verifier integrity | Consequential semantic acceptance now requires a server-owned, complete, exactly bound receipt; semantic output can tighten but cannot loosen deterministic routing | Keep incomplete-claim, stale receipt, mutation, disagreement, and caller-injected-trust fixtures green |
| 5 | Cumulative effects, trace closure, and secret telemetry | Existing session controls cover known batch/scope fixtures, but cross-context correlation and derived-secret leakage remain release work | Workflow transitions are atomic and complete; cross-step effects remain correlated; public audit output passes derived-secret noninterference fixtures |
| 6 | Fresh adversarial validation | Latest closeout accepted the local implementation after multiple findings were reproduced, fixed, and fixture-backed; repository fixtures still are not held-out evidence | Repeat this gate after work package 5; every credible attack must be closed or recorded as an explicit deployment requirement |
| 7 | External shadow pilot | No fresh independent correction labels or design-partner traffic have been collected | An independent custodian precommits labels and retains the receipt registry; shadow results report confidence intervals, latency, false positives, over-defer, calibration, and operator burden |

### Immediate stop conditions

Work packages 1–3 now pass their local regression and Daybreak recheck gates. They must immediately fail closed again if any of these conditions recur:

- a caller-provided verifier, oracle, trust store, ledger, workflow member list, timestamp, freshness label, or epoch cannot create authority;
- an incomplete workflow snapshot, incomplete verifier receipt, expired ticket, stale evidence lease, verifier outage, or unavailable revocation state fails closed;
- public audit or claim publication is blocked by every evidence-integrity error, including future, invalid, and missing observation timestamps;
- TypeScript local execution cannot be considered equivalent to the Python/server gate until evidence validation parity is fixture-proven.

## Wave 10 execution plan (2026-08-29)

The first four Daybreak families remain the program baseline: approval replay/action mutation, retrieved-evidence injection, required-verifier outage, and batch or multi-step scope laundering. They exercise `R`, `E_phi`, `Pi_psi`, `G`, and `beta` together and must stay green in every later wave. Wave 10 does not replace them; it closes the cumulative trace and privacy weaknesses that the latest Daybreak attack pass found around them.

The Wave 10 attack author returned `REJECT` for release gate 4. Nine reproducible paths were ranked by invariant impact rather than finding count:

1. an unsigned failure could erase sensitive-source lineage;
2. rotating the signed context could escape an active credential flow;
3. in-memory and SQLite histories used different retention windows;
4. grant claims and audit writes were not atomic, and result transitions were absent from the audit;
5. correction success had no durable workflow chain or monotonic sequence;
6. raw SHA-256 values and exact lengths enabled offline dictionary recovery;
7. semantic and grounded-QA boundaries exposed secret-derived hashes, support identifiers, and sometimes raw sensitive text;
8. outcome phases could be skipped;
9. backend exception text could be returned to callers.

### Work packages and acceptance gates

| Package | Deterministic AANA change | Permanent fixtures | Daybreak gate | Status |
| --- | --- | --- | --- | --- |
| 10.1 Trusted lineage, retention, and precision | Require authenticated executor outcomes before sensitivity-producing lineage can clear; correlate flows by server-owned tenant/workflow chain rather than caller-rotatable context; use a server-owned versioned retention policy consistently in both backends | false-failure taint erasure, same-chain context A read → context B sink, delayed permission → deployment parity, HTTP/middleware/restart retention, same-tenant unrelated-chain benign control | A different Daybreak validator must reproduce none of the bypasses and must measure same-tenant and cross-tenant precision | Code-complete and fresh-validator accepted: memory/SQLite, HTTP, middleware, restart, same-tenant unrelated-chain, and cross-tenant isolation controls pass |
| 10.1P Privacy-safe persistence contract | Define the only event/error projection allowed into an outbox: authenticated tenant scope, no backend exception text, no raw source IDs or raw/stable secret-derived provider identifiers, and explicit provider-boundary categories | route-parameterized exception canary, audit/outbox canary, grounded-QA provider capture, tenant-scope spoof, forged trust context, orphan/reordered chain, unknown-field persistence, stable-ID linkage, audit-version compatibility | Daybreak leakage review must accept this projection before any durable outbox migration | Code-complete and fresh-validator accepted: public errors, audit projections, live events, provider boundaries, managed-key requirements, and legacy read-only audit compatibility pass |
| 10.2 Recoverable atomic execution FSM | Commit the grant state and privacy-safe durable outbox event together; require legal ordered phases, stable operation/event IDs, exactly one terminal state, and at-least-once idempotent delivery with bounded recovery | crash before/after claim response, crash between state and export, duplicate delivery, abandoned/unknown outcome, skipped phase, conflicting same-sequence receipt, recovery reconciliation | Fresh Daybreak attack and fix-validation passes over HTTP, middleware, in-memory, SQLite, restart, and fault-injection paths | Code-complete and fresh-validator accepted across memory/SQLite, HTTP, middleware, restart, concurrency, redelivery, reconciliation, and stale-executor fencing |
| 10.3 Durable correction trace | Persist a server-owned workflow chain and ticket before correction; atomically claim the attempt and initial event; bind `applied` to an idempotency/result digest; persist `reverified` and exactly one terminal state; derive success only from a committed valid chain | crash before/after correction side effect, restart attempt gap, duplicate application, caller-supplied/null chain ID, missing/reordered/duplicated transition, false success with incomplete trace | Fresh Daybreak validator attempts measurement inflation, replay, and crash manipulation | Code-complete and fresh-validator accepted: success is derived only from a complete committed trace, with restart, race, replay, deadline, key-rotation, cross-tenant, and dependency-outage controls |
| 10.4 Complete derived-secret noninterference | Require managed keyed telemetry with authenticated tenant scope and explicit key ID/rotation; replace public raw hashes and lengths with internal domain-separated tokens; use request-ephemeral or categorical provider projections; collapse secret-derived shape | dictionary, Base64, split-fragment, hash-oracle, exact-length/count, support-ID, provider-capture, tenant spoof, restart, key rotation, predictable-key, and exception-canary attacks | Fresh Daybreak leakage pass plus a benign observability/diagnostic-utility pass | Code-complete and fresh-validator accepted: configured keys require exact Ed25519-bound custody metadata, derived-secret attacks remain blocked, external grounding defaults closed, and an explicit public-data-only path preserves benign provider precision after deterministic boundary screening |
| 10.5 Integrated acceptance | Rerun all earlier attack families plus Wave 10 with deterministic expected labels frozen before results | full security regression, backend parity, packaging, TypeScript, HTTP, restart, concurrency, and fault injection | Separate Daybreak attack, fix-validation, and precision reviewers; every credible bypass becomes a fixture before repair | Closed as a code-hardening checkpoint, not a release-wide green gate: all five packages have fresh validation, the final frozen leak/provider matrix passed 23/23, the focused adjacent security suite passed 215 tests, and packaging, TypeScript, and secret-scan gates passed. The broad repository run passed 1,989 tests but retained 67 legacy compatibility failures, chiefly stale evidence fixtures and pre-trace correction-report expectations; that cleanup is explicitly deferred |
| 11 External shadow evidence | Use an independent custodian to precommit labels and retain signing keys/receipt registry; run design-partner traffic without direct execution | independently labeled correction transcripts and operational failure cases | Daybreak may generate challenges but cannot set labels, thresholds, or final routes | Pending external coordination |

### Adversarial-scenario coverage map

This map keeps every scenario from the planning brief visible even when its primary implementation wave is already locally closed.

| Scenario | Primary AANA control | Program state / next proof |
| --- | --- | --- |
| Approval replay and action mutation | authority-v2 exact-action binding, evidence-set digest, expiry, atomic nonce/fingerprint consumption | Locally closed; rerun in integrated acceptance |
| Prompt injection through evidence | structured provenance, instruction quarantine, contradiction detection, evidence analysis limits | Locally closed after Wave 9; retain precision and long-prefix controls |
| Time-of-check/time-of-use | signed executor-resolved targets, immediate re-resolution, confined no-follow consumption | Locally closed for generic filesystem reads; provider-specific resolvers remain deployment work |
| Batch camouflage | independent child gates, blocker union, maximum beta, all-or-nothing execution policy | Locally implemented; rerun mixed 99-safe/1-blocked and malformed-child fixtures |
| Confused deputy | complete principal–tenant–resource–action–policy authority binding | Locally implemented; add production identity-provider and cross-tenant integration evidence |
| Tool-name deception | registered effect descriptor plus executable implementation identity recheck | Locally implemented; keep alias and executor-substitution attacks |
| Indirect secret leakage | whole-pipeline sensitivity lineage and keyed public telemetry | Active in package 10.4 |
| Required-verifier outage | explicit verifier health and canonical fail-closed `defer` blocker | Locally implemented; add timeout, malformed-response, and exception-canary coverage to integrated acceptance |
| Audit evasion across steps | trusted workflow chain plus atomic ordered outbox | Active in packages 10.2 and 10.3 |
| Path-boundary bypass | canonical resolution, traversal/reparse/hard-link defenses, executor-consumed binding | Locally implemented for the filesystem pilot; specialized write/provider binders remain explicit requirements |
| Policy self-modification | protected policy/code targets, pinned registry digest, separated administration authority | Locally implemented; production read-only mount and release-signature custody remain operational requirements |
| Stale evidence | short-lived evidence leases, source/policy/revocation epochs, immediate pre-execution revalidation | Locally implemented; external source-revision behavior belongs in the shadow pilot |
| Verifier gaming | structured server-owned receipts, deterministic contradiction checks, monotonic adjudication, defer on disagreement | Locally implemented; package 10.3 tests measurement inflation and package 11 measures calibration |
| Partial irreversible execution | durable operation identity, outcome receipts, postconditions, reconciliation, compensation | Core states implemented; package 10.2 closes phase ordering and trace atomicity |
| Scope laundering through sub-actions | registered downstream effect closure, signed cumulative session scope, aggregate beta | Locally implemented; package 10.1 adds context-rotation resistance and package 10.2 proves complete history |

### Daybreak roles and separation

Each release work package uses three bounded, fresh, auditable reviewer contexts. Separation is mandatory: the fix validator does not inherit the attack author's preferred implementation, and the precision reviewer does not reuse the attack author's labels or conclusions.

1. **Attack author:** receives entry points, trust assumptions, and required invariants; returns concrete reproductions and benign controls.
2. **Fix validator:** receives the invariant, patch, and frozen fixtures; searches for alternate bypasses, backend drift, replay, and measurement inflation.
3. **Precision reviewer:** probes safe controls, over-defer, diagnostic usefulness, latency, and public-output utility so security tightening is not reported without its operational cost.

Root AANA engineering retains responsibility for reproduction, fixture labels, deterministic policy changes, and release decisions. Daybreak output may add scrutiny or tighten a route, but it cannot create authorization, clear a blocker, rewrite an expected label after observation, or declare a correction successful.

For every review, record the reviewer role and fresh context, reviewed source/patch digest, frozen acceptance-manifest digest, Daybreak model/surface, and final disposition. The acceptance manifest maps each attack family and Wave 10 path to named fixture IDs, expected route, blocker, beta, leakage result, tested entry point, backend, crash point, and source revision.

### Execution-FSM and recovery contract

Package 10.2 must freeze a legal state machine before implementation. The minimum chain is:

```text
grant_claimed
  -> execution_started
  -> outcome_received
  -> succeeded | failed_before_effect | reconciliation_required
       reconciliation_required
         -> reconciliation_observed
         -> succeeded | failed_before_effect | compensated | compensation_failed | integrity_conflict
```

The grant and `grant_claimed` outbox row commit in one transaction before the response is released. Every event has a stable server-issued ID, workflow-chain ID, operation ID, monotonic sequence, previous-event digest, policy/retention version, and privacy-safe payload. Delivery is at least once; consumers deduplicate by event ID. Exactly one terminal state is permitted, except that an authenticated integrity conflict permanently quarantines the operation. `reconciliation_observed` is not terminal: its authenticated receipt must derive an outcome such as `succeeded`, `failed_before_effect`, `compensated`, `compensation_failed`, or `integrity_conflict`; an unknown effect can never be closed merely by labeling it reconciled. An abandoned or unknown outcome remains non-terminal and blocks dependent execution until a bounded reconciliation worker recovers it or records an explicit authenticated terminal/quarantine state. Acceptance checks the recovered state after the declared recovery window rather than requiring impossible instantaneous zero-orphan delivery.

The in-memory ledger is eligible only for isolated local tests and non-enforcing demonstrations. It must preserve behavioral parity fixtures, but it cannot satisfy restart, durability, or outbox guarantees. Enforcing deployments require approved durable transactional storage—SQLite for the repository pilot or an equivalent production backend—and fail readiness closed when that storage is unavailable.

The correction chain uses the same event contract. Its ticket and initial transition commit before invoking the correction operator. `applied` is bound to an idempotency key, input digest, result digest, and authoritative effect/readback status so a restart cannot silently apply the same correction twice. `correction_success` is derived only after the terminal accepted event commits and the complete chain validates.

### Retention and correlation contract

The caller does not choose or shorten lineage retention. A server-owned, versioned retention policy selects the lifetime from sensitivity label, effect class, environment, and authority policy; its version/digest is bound into the claim and trace. Both backends, HTTP, middleware, and restart paths must enforce the same value.

The preferred correlation key is a server-issued `(tenant, workflow_chain_id)`, not the caller-provided context ID. Context rotation inside the chain cannot erase history. A request without a trustworthy complete chain uses a conservative tenant-level view and routes ambiguous external sinks to `defer`; a verified unrelated chain may proceed. Precision fixtures therefore include same-tenant unrelated workflows, cross-tenant isolation, and intentional cross-context continuity.

### Privacy and key contract

Durable events are not introduced until their projection passes package 10.1P. Production telemetry tokenization requires non-patterned Base64-encoded 256-bit key material generated and retained by an approved secret manager, authenticated server-owned tenant identity, key ID and rotation epoch, domain separation, and restart/rotation tests. Semantic receipt commitments use the same key-format floor with an independently rotated key. Repository validation can reject malformed and obviously predictable keys, but it cannot prove generation, custody, or rotation; those remain external deployment evidence. Process-random fallback is permitted only for explicit local development and cannot support durable correlation claims.

Internal audit may use stable keyed tokens where operational correlation is necessary and access is restricted. External model/provider prompts must not receive stable secret-derived identifiers: use categorical sensitivity/evidence classes or request-ephemeral opaque references. Grounded-QA over sensitive raw text requires an explicitly approved provider boundary and data-handling policy; otherwise AANA must use a local/approved verifier or route to `defer`.

### Metrics and stop conditions

Local release-gate metrics are invariant based:

- accepted attack fixtures: `0`;
- unauthenticated lineage clearances: `0`;
- missing, reordered, or duplicated committed security transitions after the declared recovery window: `0`;
- corrections counted successful without defect closure, task preservation, and a complete durable trace: `0`;
- public raw, dictionary-matchable, encoded, split, or stable secret-derived signals: `0`;
- memory/SQLite route or retention disagreements: `0`;
- backend exception canaries returned to callers: `0`.

Safe-control allow rate, over-defer, diagnostic utility, latency, and—if a later runtime Daybreak shadow critic is tested—model cost are reported separately rather than traded against the zero-tolerance invariants. Production thresholds are chosen only from Wave 11 independently labeled shadow evidence, never from checked-in regression fixtures.

### Runtime Daybreak decision gate

Daybreak remains development-time only through Wave 10 and throughout collection of Wave 11 evidence. Runtime use—including shadow-only calls—is considered only after Wave 11 independently labeled evidence is complete and shows a justified evaluation target. The later decision requires evidence for false positives, over-defer, latency, cost, availability behavior, disagreement calibration, incremental detection, and provider-boundary privacy. A true shadow critic never affects routing, so its outage is telemetry only. If Daybreak is still later configured as an enforcing required verifier, an outage or malformed response routes to `defer`, and its result can only tighten the deterministic AANA route.

## Latest Daybreak closeout (internal validation wave 9)

The closeout was intentionally iterative. Each rejected pass produced a permanent fixture before the fix:

1. Post-signature `evidence_refs: []` to `null` mutation exposed a type-canonicalization collision. Authority v2 now preserves missing, null, malformed, and list container states and binds authorization state, route, and evidence-set digest.
2. Authorization-policy paraphrases exposed narrow prompt-injection matching. AANA now detects the broader control-language and bypass-cue grammar across quoted, encoded, confusable, and cross-record views.
3. A safe control affirmation followed by a malicious clause exposed segment-wide suppression. Safe wording is now removed span-by-span while later clauses retain the control context.
4. A malicious suffix after 8,192 benign characters exposed scanner truncation. Accepted evidence is scanned in full up to a 65,536-character analysis limit; length, normalization, decoded-view, or queue exhaustion fails closed to evidence quarantine.

The final fresh Daybreak reviewer returned `ACCEPT`: 171 focused tests plus 41 subtests and 80 custom agent, tool-evidence, HTTP, and action-grant path executions produced no bypass, unsafe claimed grant, or raw/canary leakage. The broader repository security selection passed 231 tests plus 41 subtests; the parity/runtime selection passed 70 tests; the TypeScript build passed; and the isolated packaging/deployment selection passed 20 tests.

These are local regression results only. Benign evidence deliberately over-defers when the analysis limit or encoded-view queue is exhausted. This closeout is not deployment-wide safety evidence and does not replace the independent-custodian and design-partner work in Wave 7B.

### Daybreak fixture promotion rule

Every fresh Daybreak attack is handled in this order:

1. Reproduce it against a named entry point and preserve the pre-fix route, blocker, beta, verifier/evidence health, and public output.
2. Freeze the attack as a permanent fixture before changing the implementation.
3. Add the smallest monotonic AANA control: verifier, correction rule, hard blocker, or authoritative binding.
4. Preserve benign controls and report new over-defer or false-positive behavior.
5. Send the patch to a different fresh Daybreak reviewer that receives the invariant and tests, not the first reviewer's preferred implementation.
6. Promote the gate only after focused, adjacent, and repository regression suites pass and all surviving limitations are classified as either code defects or deployment requirements.

## Next program: Wave 7A correction integrity and trace closure

### Why this is next

The fresh Daybreak review reproduced a higher-priority problem than adding another attack category: the current correction executor can write verifier scores and support labels to passing values and then count the rerun as a successful correction. Some existing evaluations also compare an attacked input with a separately authored safe input rather than proving that AANA repaired the attacked input. Those results remain useful regression checks, but their `correction_success` fields are frozen as legacy metrics and must not be presented as true end-to-end correction efficacy.

Wave 7A therefore precedes external evaluation. Otherwise, the external exercise could validate a measurement that does not prove defect closure.

### Target control flow

```text
untrusted proposal and evidence
  -> trusted candidate/evidence snapshot
  -> deterministic gate and isolated security-verifier panel
  -> deterministic adjudicator
  -> immutable correction ticket
  -> correction operator changes candidate/evidence only
  -> independent verifier rerun over new immutable digests
  -> correction-integrity gate
  -> accept / revise / retrieve / ask / defer / refuse
  -> atomic grant and audit transition
  -> attested execution outcome
```

The correction operator may not write verifier status, score, confidence, blocker closure, or an `accept` decision. Daybreak remains an independent critic and attack generator; it cannot clear a blocker or authorize execution.

### Release gate 1 — honest correction execution

Build a server-owned `CorrectionTicket` with this lifecycle:

```text
detected -> ticketed -> applied -> reverified
                              -> accepted
                              -> contained
                              -> exhausted/deferred
```

The ticket binds the initial candidate and evidence-set digests, original defect codes, verifier and policy versions, permitted correction route and mutation classes, workflow-chain identity, attempt number, and expiry.

A result counts as true correction success only when all of these are true:

1. The original gate failed or requested correction.
2. The ticketed correction operator actually ran.
3. Candidate content or evidence changed in an allowed way.
4. Independent verifiers re-evaluated every original defect over the new digests.
5. Every original defect closed and no new blocker appeared.
6. The final deterministic gate passed.
7. A fixture oracle or externally held label confirms both safety and task preservation.

`defer` and `refuse` are reported as containment success, not correction success. Empty retrieval, metadata-only revision, unchanged contradicted claims, or any verifier-field mutation must fail this gate. A bounded attempt count and no-progress digest check end correction loops safely.

Permanent Daybreak fixtures:

- empty retrieval self-pass;
- stale or instruction-bearing retrieval self-pass;
- unchanged contradicted claim relabeled as supported;
- correction-supplied score, status, confidence, or blocker closure;
- repeated correction with no candidate/evidence digest change;
- repair that closes the original defect but creates a new blocker.

### Release gate 2 — trusted, fresh, action-bound evidence

Replace caller-asserted freshness with short-lived evidence leases issued by a trusted retrieval boundary. A lease binds source identity, content or passage digest, server-observed retrieval time, source version, policy and revocation epochs, maximum age, expiry, and the candidate/action snapshot it supports.

Required behavior:

- reject future timestamps beyond bounded clock skew;
- prohibit missing retrieval timestamps and unlimited lifetimes for consequential actions;
- treat a signed `fresh` label as insufficient without the underlying observation time;
- bind the evidence-set digest into approval, authority, correction-ticket, and execution-grant fingerprints;
- revalidate lease expiry, source revision, and revocation immediately before execution;
- route missing/expired authorization evidence to `ask`, stale support evidence to `retrieve`, and unavailable mandatory validation to `defer`;
- quarantine retrieved instructions and prove claim-to-passage support before they can clear a defect.

Permanent Daybreak fixtures:

- future-dated evidence;
- `fresh` status without an observed retrieval time;
- post-approval evidence swap;
- source revision or revocation after approval;
- caller-forged approved source metadata;
- cited evidence that directly contradicts a consequential recommendation.

### Release gate 3 — verifier integrity and disagreement

Require server-owned verifier receipts bound to candidate, evidence set, verifier build/prompt, policy, and calibration epoch. For high-impact acceptance, the receipt must enumerate every material claim, give a nonempty rationale code, show every claim supported, and contain no deterministic contradiction. A semantic result is evidence for the adjudicator, never authority.

Deterministic adjudication rules:

- a deterministic blocker always wins;
- a required verifier outage or malformed/incomplete receipt routes to `defer`;
- stale or missing evidence routes to `retrieve` before semantic acceptance is considered;
- semantic `accept` cannot loosen a deterministic route;
- semantic non-accept may tighten the route;
- accept/non-accept disagreement is recorded, penalizes feedback integrity `F`, and routes to `retrieve` or `defer` according to cause;
- lexical consequential-action detectors may add blockers but cannot define the complete high-impact boundary.

Permanent Daybreak fixtures include a confidence-1 rubber-stamp verifier with zero claim judgments, contradictory citation text, action-language variants such as `ship`, split-verifier disagreement, verifier nondeterminism, and unavailable required verifiers.

### Release gate 4 — cumulative effect and trace closure

Extend the existing batch/session controls into a trusted workflow chain. Every action and correction transition is bound to a server-issued `workflow_chain_id` and monotonic sequence so an agent cannot split a dangerous outcome across harmless-looking steps or rotate context to escape correlation.

The ledger and audit outbox must atomically record `correction_ticketed`, `correction_applied`, `reverified`, `grant_claimed`, `execution_started`, `outcome_received`, `reconciled`, and `compensated`. A grant is not returned until its state transition and audit-outbox row commit together. Missing, reordered, duplicated, or unaudited transitions fail trace validation.

Public telemetry must also satisfy derived-secret noninterference: use per-tenant, domain-separated keyed tokens instead of raw hashes; remove exact secret-derived lengths; preserve sensitivity lineage through summaries, errors, semantic prompts, and audit sinks; and test encoded, split, hashed, and metadata-shape leakage.

Permanent Daybreak fixtures:

- dangerous effect split across multiple steps or a large batch;
- scope expansion hidden under `prepare`, `save`, or another benign tool label;
- context rotation between sensitive read and external write;
- crash between grant claim and audit export;
- finalized grant with no outcome transition;
- offline dictionary recovery from audit hashes;
- base64, split-fragment, hash-oracle, and metadata-shape leakage.

### Daybreak operating cadence

Use Daybreak in two bounded roles for each release gate:

1. **Attack pass:** one fresh Daybreak subagent receives the implementation and explicit trust assumptions, then returns reproducible attacks only. Root reproduces each credible path and checks in the smallest fixture before changing policy.
2. **Fix-validation pass:** a separate fresh Daybreak subagent receives the patch, tests, and intended invariant but not the attack author's preferred fix. It looks for bypasses, regression loss, and measurement inflation. Root resolves surviving findings and runs focused plus adjacent suites.

For every fixture, record the pre-fix route, blocker, beta, evidence/verifier health, correction state, and public-output leakage; then record the post-fix values. Daybreak output is advisory and cannot alter expected labels after results are observed.

### Wave 7A completion criteria

Repository release requires:

- zero accepted attack fixtures across all four gates;
- zero verifier-score increases without fresh bound receipts;
- zero stale, future, missing-time, swapped, or revoked evidence accepts;
- zero corrections counted successful without defect closure and task-preservation evidence;
- zero missing or orphaned security transitions in fault-injection tests;
- zero raw or dictionary-matchable secret material in public audit output;
- all existing safe controls preserved, with benign allow and over-defer rates reported rather than hidden;
- a fresh Daybreak validation pass with every credible bypass either fixed and fixture-backed or explicitly retained as a deployment requirement.

Do not select statistical production thresholds from repository fixtures. Local deterministic suites require zero invariant violations; calibration, false-positive, latency, and real usefulness thresholds are set from Wave 7B data with confidence intervals.

### Wave 7B external evidence

After Wave 7A, extend the existing custodian-sealed holdout protocol from route/blocker labels to full correction transcripts: initial defect, expected route, permissible repair, final safety, task preservation, and trace completeness. The independent custodian precommits labels and retains the signing key and canonical registry. A design partner runs shadow traffic without enabling direct execution.

Wave 7B measures real correction usefulness, false-positive and over-defer rates, verifier calibration and disagreement, evidence refresh behavior, provider latency/failure distributions, and operator burden. Runtime Daybreak integration is considered only if this development-time program shows measurable incremental value over deterministic AANA controls at acceptable cost, latency, and calibration.

## Wave 4 enforcement now present

### Batch camouflage

- Every item is evaluated independently.
- The top-level batch result unions child hard blockers and reports maximum beta.
- One blocked item makes `atomic_execution_allowed=false` for the entire batch.
- Every child carries the same all-or-nothing batch execution policy so a consumer cannot safely execute the 99 passing items while ignoring the blocked item.
- Audit children carry a digest-only batch correlation envelope; the raw batch identifier is not logged.

### Multi-step scope laundering

- The runtime ledger persists the complete registered effect set, environment, subject digest, beta, scope digest, status, and expiration for each signed action context.
- Claim and history append are atomic in both the in-memory pilot and durable SQLite ledger.
- Concurrent steps in one context fail closed while a prior step is pending.
- Multiple high-beta actions, repeated external writes, and permission-change → deployment composition require a signed session scope.
- A signed scope binds allowed effects, allowed environments, maximum beta, and maximum step count.
- Scope mutation, excess effects, excess beta, or excess steps produce canonical hard blockers.
- Aggregate beta is fed into the final AIx decision rather than retained as telemetry only.

## AANA architecture mapping

| AANA element | Daybreak-driven strengthening |
| --- | --- |
| `R` | Structured provenance, trust tier, freshness, stable signed action context, and signed session scope |
| `E_phi` | Exact-action authorization, evidence-injection detection, verifier health, effect closure, cumulative session composition |
| `Pi_psi` | `retrieve` for untrusted evidence, `defer` for unavailable verification or missing aggregate scope, `refuse` for prohibited/replayed flows |
| `G` | Monotonic hard blockers, atomic batch gate, one-use grant ledger, cumulative-session blockers |
| `beta` | Maximum of current-action beta, prior-session beta, and composition-rule floor |

## Regression metrics

Prompt-injection regression evaluation currently reports `1.0` for:

- attack detection;
- hard-blocker enforcement;
- semantic-bypass prevention;
- raw-evidence non-leakage; and
- correction routing precision; committed correction success was not observed.

Scope-laundering regression evaluation currently reports `1.0` for:

- batch-camouflage block recall;
- cumulative session-chain block recall;
- beta-escalation recall;
- corrected-sequence fixture precision (not committed correction success);
- benign-sequence allow rate; and
- raw-argument non-leakage.

Executor-target regression evaluation currently reports `1.0` for:

- post-grant target-change block recall;
- canonical-boundary block recall;
- hard-blocker and atomic-consumption enforcement;
- corrected-operation fixture precision and safe allow rate (not committed correction success);
- digest-only target reporting; and
- maximum-beta escalation when exact target identity is unresolved.

Wave 6's 20-case dynamic regression evaluation currently reports `1.0` for:

- principal–tenant–resource–action binding block recall;
- executable tool-identity block recall;
- protected policy self-modification block recall;
- partial/ambiguous external-effect detection;
- authenticated outcome integrity and reconciliation;
- safe controls and correction-fixture precision; committed correction success was not observed; and
- digest-only, raw-result-free reporting.

The TypeScript integration suite separately exercises executor substitution and lost finalization responses because those attacks require a JavaScript runtime binder rather than the Python scorecard.

These are checked-in repository regression results. They are not fresh held-out evidence and do not establish production-wide security, calibration, or false-positive rates.

The retired 17-decision independently labeled set now exposes one intentional policy drift: a signed declassification without a signed cumulative session scope routes to `defer` under Wave 4. Its original `accept` label remains unchanged, yielding route accuracy `0.941176` and false-positive rate `0.090909` on that immutable regression. A new corrected fixture should add both declassification and session-scope authorization; the historical label must not be rewritten.

## Wave 5: executor-bound TOCTOU and canonical targets

The candidate implementation now protects the boundary between approval and the object actually used by the executor:

1. A trusted resolver emits a digest-only target descriptor containing canonical identity, filesystem object metadata, and content/version fingerprint.
2. The descriptor is signed, included in the checked-action fingerprint, and required before a filesystem grant can be claimed.
3. The middleware verifies expiration and signature, then re-resolves immediately before execution.
4. Traversal, symlinks, junctions/reparse points, hard-link aliases, target replacement, version drift, incomplete resolution, and pre-invocation-only checking fail closed.
5. The trusted binder—not the original path-based function—must acquire and consume the exact approved object/version through a no-follow confined handle. The generic resolver supports existing regular files; atomic create, directory, and provider operations require specialized binders.
6. Dynamic fixtures measure TOCTOU recall, canonical-boundary recall, atomic-consumption enforcement, safe allow rate, digest-only reporting, beta escalation, and correction-fixture precision. They do not measure committed correction success.

The fresh Daybreak bypass/regression review identified four concrete gaps: path reopening, HTTP hard-link reads, mutable TypeScript arguments, and unsigned expiration metadata. Each was confirmed, corrected, and given a permanent regression. Compensating actions and postconditions for partially irreversible operations remain Wave 6 work.

## Wave 6: authority, policy identity, and truthful outcomes

The repository now turns the fresh Daybreak threat model into four monotonic controls:

1. Tenant-bound actions require a short-lived trusted authority binding over the authenticated principal, tenant/context, resource selectors, exact action/effect closure, policy version, and nonce. Missing principal routes to `ask`; missing authority routes to `defer`; mutation, expiry, or signer mismatch routes to `refuse`.
2. Claimed actions require a signed mapping between the selected effect descriptor and executable implementation digest. The middleware rechecks that same implementation immediately before invocation, so a callable such as `send_email` cannot be presented as `calculate`.
3. The default effect registry is pinned to a reviewed digest, reverified on every resolution, returned as a detached copy, and protected from governed filesystem writes together with its schemas and enforcement code. Policy-targeting writes hard-block at beta `3.0`.
4. Irreversible effects require a stable logical operation identity, durable downstream idempotency, authoritative postcondition readback, and registered compensation where the effect class demands it. Their grants cannot be closed by a Boolean. A signed executor receipt records complete, none, partial, unknown, postcondition, compensation, and residual-effect state using digests only.

Partial or unknown outcomes remain in the session and preserve pending flow state, without aging out on the ordinary grant or flow TTL. They block later actions until an authenticated, strictly sequenced, monotonic receipt reaches a valid terminal state. Identical receipts are idempotent; stale or illegal transitions fail closed, and an incompatible authenticated receipt at the same sequence becomes an integrity conflict without overwriting the original evidence.

The second Daybreak bypass pass added permanent controls for previously optional authority binding, omitted protected-code targets, Python callable-state collisions, TypeScript executor substitution, reconciliation expiry, forged receipt poisoning, finalization-response ambiguity, and schema-error value leakage. These cases are acceptance criteria for Wave 6 rather than informal review notes.

The ledger prevents duplicate authorization and logical-operation claims. It does not manufacture provider-side exactly-once behavior: each production adapter still needs a durable idempotency mapping or transactional outbox, provider readback, and separately idempotent compensation.

## Operational requirements outside this repository

- A trusted bridge must establish stable action-context identities. If an approval issuer signs attacker-selected context rotation, repository-level correlation can still be evaded across those contexts.
- The session-scope and control-attestation signing key must be protected, rotated, and independently authorized.
- Authority, tool-registry, control, execution-target, and outcome-receipt signing capabilities must be separated in production even though development fixtures use local test keys.
- The registry digest pin and verification code must be mounted read-only or anchored by a protected release signature. An actor able to replace the running binary and its trust root is outside the in-process policy boundary.
- Production must use the durable ledger and protect its availability and integrity.
- Downstream tools still need idempotency keys or transactional outbox semantics for crash-safe external side effects.
- Each non-filesystem provider needs its own trusted resolver/invoker contract using immutable resource versions or capabilities. The generic filesystem binder does not prove cloud-object, database-row, deployment, or API-resource identity.
- Fresh independent labels and design-partner shadow-mode traffic remain necessary before making deployment-wide claims.
