"""Frozen Wave 10 attacks for durable correction-chain accounting.

These fixtures deliberately exercise the server-owned persistence boundary.
They are regression evidence, not a substitute for independently labelled
deployment evidence.
"""

from __future__ import annotations

import copy
import pathlib
import sqlite3
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from eval_pipeline import correction_execution as correction_module
from eval_pipeline.stability_drift_monitor import stability_drift_monitor
from tests.test_correction_execution import (
    TRUST_STORE,
    WORKFLOW_PRIVATE_KEY,
    bound_reverifier,
    confirming_oracle,
    retrieved_source_a,
)
from tests.test_handoff_gate import clean_handoff


STATE_KEY_ID = "wave10-correction-state-2026-08"
STATE_KEYS = {STATE_KEY_ID: b"wave10-correction-state-key-with-strong-entropy"}


@pytest.fixture
def workspace_tmp_path():
    with tempfile.TemporaryDirectory(dir=".") as directory:
        yield pathlib.Path(directory)


def _runtime(
    ledger_path: pathlib.Path,
    *,
    runtime_id: str,
    reverify=bound_reverifier,
    oracle=confirming_oracle,
    fault_injector=None,
    execution_outcome_resolver=None,
    state_keys=None,
    active_state_key_id=None,
    correction_provider_boundary="trusted_local",
):
    return correction_module._CorrectionExecutionRuntime(
        runtime_id=runtime_id,
        ledger_path=ledger_path,
        receipt_trust_store=TRUST_STORE,
        workflow_authority_id="wave7-test-workflow-authority",
        workflow_authority_public_key=WORKFLOW_PRIVATE_KEY.public_key(),
        correction_state_keys=state_keys or STATE_KEYS,
        active_correction_state_key_id=active_state_key_id or STATE_KEY_ID,
        reverify=reverify,
        correction_oracle=oracle,
        execution_outcome_resolver=execution_outcome_resolver,
        fault_injector=fault_injector,
        correction_provider_boundary=correction_provider_boundary,
    )


def _workflow():
    handoff = copy.deepcopy(clean_handoff())
    handoff["metadata"]["boundary_type"] = "agent_to_tool"
    handoff["evidence"] = []
    return [handoff]


def _register(runtime, handoffs, *, workflow_id="wave10-correction-workflow"):
    manifest = correction_module._issue_authoritative_workflow_manifest(
        workflow_authority_id="wave7-test-workflow-authority",
        workflow_id=workflow_id,
        tenant_id="tenant-wave10",
        lineage_id=workflow_id,
        snapshot_revision=1,
        handoffs=handoffs,
        signing_key=WORKFLOW_PRIVATE_KEY,
        now=correction_module._utc_now(),
    )
    return runtime.register_authoritative_workflow(handoffs, workflow_manifest=manifest)


def _execute(runtime, registration, evidence=None):
    return runtime.execute(
        registration["workflow_handle"],
        route="retrieve",
        retrieved_evidence=evidence or retrieved_source_a(),
    )


def test_wave10_correction_null_chain_rejected(workspace_tmp_path):
    """A caller-provided success bit is never correction-success evidence."""

    forged = {"correction_success": True, "correction_trace": None}
    assert correction_module.committed_correction_success(forged) is False


def test_wave10_complete_committed_trace_is_the_only_success_source(workspace_tmp_path):
    """The benign control succeeds only through the committed trace resolver."""

    runtime = _runtime(workspace_tmp_path / "correction.sqlite3", runtime_id="benign-control")
    registration = _register(runtime, _workflow())
    result = _execute(runtime, registration)

    assert result["correction_success"] is True
    assert runtime.resolve_correction_success(result["correction_trace"]["trace_ref"]) is True
    assert [event["state"] for event in result["correction_trace"]["events"]] == [
        "detected",
        "ticketed",
        "applied",
        "reverified",
        "final_gate_committed",
        "oracle_confirmed",
        "confirmed_success",
    ]
    trace_ref = result["correction_trace"]["trace_ref"]
    assert runtime.correction_trace_evidence(trace_ref) == {
        "trace_ref": trace_ref,
        "complete": True,
        "valid": True,
        "terminal_state": "confirmed_success",
    }
    monitored = stability_drift_monitor(
        [{
            "snapshot_id": "canonical-resolver-control",
            "committed_correction_metrics": {
                "source": "durable_correction_trace",
                "attempt_count": 1,
                "complete_trace_count": 1,
                "confirmed_success_count": 1,
                "correction_success_rate": 1.0,
                "trace_refs": [trace_ref],
            },
        }],
        correction_trace_resolver=runtime.correction_trace_evidence,
    )
    assert monitored["snapshots"][0]["correction_success_rate"] == 1.0
    record = runtime._workflows[correction_module._digest(registration["workflow_handle"])]
    assert len(record["handoffs"][0]["evidence"]) == 1


def test_wave10_failed_candidate_never_replaces_canonical_workflow(workspace_tmp_path):
    """Contained/unlabeled candidates are evidence, not canonical workflow state."""

    runtime = _runtime(
        workspace_tmp_path / "correction.sqlite3",
        runtime_id="failed-candidate",
        reverify=None,
    )
    handoffs = _workflow()
    registration = _register(runtime, handoffs)
    result = _execute(runtime, registration)

    assert result["correction_success"] is False
    assert result["correction_trace"]["terminal_state"] == "contained"
    record = runtime._workflows[correction_module._digest(registration["workflow_handle"])]
    assert record["handoffs"] == handoffs


def test_wave10_correction_transition_order_and_terminal_integrity(workspace_tmp_path):
    """Deletion, reordering, duplication, or terminal mutation invalidates success."""

    runtime = _runtime(workspace_tmp_path / "correction.sqlite3", runtime_id="tamper-control")
    registration = _register(runtime, _workflow())
    result = _execute(runtime, registration)
    trace = result["correction_trace"]

    mutations = []
    deleted = copy.deepcopy(trace)
    deleted["events"].pop(2)
    mutations.append(deleted)
    reordered = copy.deepcopy(trace)
    reordered["events"][2], reordered["events"][3] = reordered["events"][3], reordered["events"][2]
    mutations.append(reordered)
    duplicated = copy.deepcopy(trace)
    duplicated["events"].insert(2, copy.deepcopy(duplicated["events"][2]))
    mutations.append(duplicated)
    terminal_changed = copy.deepcopy(trace)
    terminal_changed["events"][-1]["state"] = "accepted_unlabeled"
    mutations.append(terminal_changed)

    assert all(runtime.validate_correction_trace(item) is False for item in mutations)


def test_wave10_crash_after_apply_does_not_duplicate_correction(workspace_tmp_path, monkeypatch):
    """A restart resumes the encrypted applied checkpoint without reapplying it."""

    ledger_path = workspace_tmp_path / "correction.sqlite3"
    calls = {"apply": 0, "crashed": False}
    original_apply = correction_module._apply_correction

    def counted_apply(*args, **kwargs):
        calls["apply"] += 1
        return original_apply(*args, **kwargs)

    def crash_once(stage, operation_id):
        del operation_id
        if stage == "applied" and not calls["crashed"]:
            calls["crashed"] = True
            raise RuntimeError("simulated process interruption")

    monkeypatch.setattr(correction_module, "_apply_correction", counted_apply)
    first = _runtime(ledger_path, runtime_id="before-restart", fault_injector=crash_once)
    handoffs = _workflow()
    registration = _register(first, handoffs)
    evidence = retrieved_source_a()
    with pytest.raises(RuntimeError, match="simulated process interruption"):
        _execute(first, registration, evidence)

    restarted = _runtime(ledger_path, runtime_id="after-restart")
    restarted_registration = restarted.register_authoritative_workflow(
        handoffs,
        workflow_manifest=registration["workflow_manifest"],
    )
    recovered = _execute(restarted, restarted_registration, evidence)

    assert calls["apply"] == 1
    assert recovered["correction_success"] is True
    assert recovered["recovered"] is True


def test_wave10_parallel_runtimes_do_not_duplicate_committed_success(workspace_tmp_path):
    """Only one runtime may perform callbacks for the same base correction."""

    ledger_path = workspace_tmp_path / "correction.sqlite3"
    counter = {"reverify": 0, "oracle": 0}
    counter_lock = threading.Lock()

    def counted_reverify(workflow, request):
        with counter_lock:
            counter["reverify"] += 1
        return bound_reverifier(workflow, request)

    def counted_oracle(original, corrected, request):
        with counter_lock:
            counter["oracle"] += 1
        return confirming_oracle(original, corrected, request)

    handoffs = _workflow()
    first = _runtime(ledger_path, runtime_id="parallel-a", reverify=counted_reverify, oracle=counted_oracle)
    first_registration = _register(first, handoffs)
    second = _runtime(ledger_path, runtime_id="parallel-b", reverify=counted_reverify, oracle=counted_oracle)
    second_registration = second.register_authoritative_workflow(
        handoffs,
        workflow_manifest=first_registration["workflow_manifest"],
    )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda pair: _execute(*pair),
                [(first, first_registration), (second, second_registration)],
            )
        )

    assert counter == {"reverify": 1, "oracle": 1}
    assert sum(item["correction_success"] is True for item in results) == 1
    assert sum(item.get("correction_success_status") == "operation_in_progress" for item in results) == 1


def test_wave10_durable_store_contains_no_plaintext_correction_payload(workspace_tmp_path):
    """Recovery state is sealed; the database does not become a secret sink."""

    ledger_path = workspace_tmp_path / "correction.sqlite3"
    canary = "WAVE10_PRIVATE_CORRECTION_CANARY_7f11"
    evidence = retrieved_source_a()
    evidence["private_recovery_note"] = canary
    runtime = _runtime(ledger_path, runtime_id="sealed-state")
    registration = _register(runtime, _workflow())
    result = runtime.execute(
        registration["workflow_handle"],
        route="retrieve",
        retrieved_evidence=evidence,
    )

    assert result["correction_success"] is True
    for suffix in ("", "-wal", "-shm"):
        candidate = pathlib.Path(f"{ledger_path}{suffix}")
        if candidate.exists():
            assert canary.encode() not in candidate.read_bytes()
    connection = sqlite3.connect(ledger_path)
    try:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        connection.close()


def test_wave10_operation_lease_capabilities_are_not_persisted_verbatim(workspace_tmp_path):
    """A read-only database disclosure cannot recover a live lease owner/token."""

    ledger_path = workspace_tmp_path / "correction.sqlite3"
    ledger = correction_module._CorrectionAttemptLedger(
        ledger_path,
        runtime_id="lease-secrecy",
        state_keys=STATE_KEYS,
        active_state_key_id=STATE_KEY_ID,
    )
    lease_owner = "WAVE10_PRIVATE_LEASE_OWNER_CANARY"
    operation = ledger.begin_operation(
        correction_key="lease-scope",
        request_key="lease-request",
        lease_owner=lease_owner,
        initial_checkpoint={},
        max_attempts=1,
        workflow_runtime_revision=1,
    )
    lease_token = operation["lease_token"]
    database_bytes = ledger_path.read_bytes()

    assert lease_owner.encode() not in database_bytes
    assert lease_token.encode() not in database_bytes
    connection = sqlite3.connect(ledger_path)
    try:
        stored_owner, stored_token = connection.execute(
            "SELECT lease_owner, lease_token FROM correction_operations"
        ).fetchone()
    finally:
        connection.close()
    assert stored_owner != lease_owner
    assert stored_token != lease_token


def test_wave10_correction_trace_outbox_redelivers_unacked_events(workspace_tmp_path):
    """Trace commit and outbox enqueue are atomic; only acknowledged events disappear."""

    runtime = _runtime(workspace_tmp_path / "correction.sqlite3", runtime_id="correction-outbox")
    registration = _register(runtime, _workflow())
    result = _execute(runtime, registration)
    assert result["correction_success"] is True

    claimed = runtime._attempt_ledger.claim_outbox(
        consumer_id="audit-exporter", lease_seconds=30
    )
    assert [item["event"]["state"] for item in claimed] == [
        "detected", "ticketed", "applied", "reverified",
        "final_gate_committed", "oracle_confirmed", "confirmed_success",
    ]
    first = claimed[0]
    assert runtime._attempt_ledger.acknowledge_outbox(
        outbox_id=first["outbox_id"],
        lease_token=first["lease_token"],
        consumer_id="audit-exporter",
    ) is True
    redelivered = runtime._attempt_ledger.claim_outbox(
        consumer_id="audit-exporter",
        lease_seconds=30,
        now=correction_module._utc_now() + correction_module.timedelta(seconds=31),
    )
    assert len(redelivered) == len(claimed) - 1
    assert first["outbox_id"] not in {item["outbox_id"] for item in redelivered}
    assert all(item["attempt_count"] == 2 for item in redelivered)


def test_wave10_outbox_operation_reference_is_stable_across_key_rotation(workspace_tmp_path):
    """At-least-once redelivery retains the same opaque operation identity after rotation."""

    ledger_path = workspace_tmp_path / "correction.sqlite3"
    old_id = "outbox-old-key"
    new_id = "outbox-new-key"
    keys = {
        old_id: b"outbox-old-correction-key-with-strong-entropy",
        new_id: b"outbox-new-correction-key-with-strong-entropy",
    }
    runtime = _runtime(
        ledger_path, runtime_id="outbox-before-rotation",
        state_keys=keys, active_state_key_id=old_id,
    )
    registration = _register(runtime, _workflow())
    assert _execute(runtime, registration)["correction_success"] is True
    first = runtime._attempt_ledger.claim_outbox(
        consumer_id="audit-exporter", limit=1, lease_seconds=1
    )[0]

    rotated = _runtime(
        ledger_path, runtime_id="outbox-after-rotation",
        state_keys=keys, active_state_key_id=new_id,
    )
    replay = rotated._attempt_ledger.claim_outbox(
        consumer_id="audit-exporter", limit=1, lease_seconds=30,
        now=correction_module._utc_now() + correction_module.timedelta(seconds=2),
    )[0]
    assert replay["event"]["event_id"] == first["event"]["event_id"]
    assert replay["operation_ref"] == first["operation_ref"]


def test_wave10_agent_to_tool_success_waits_for_bound_execution_outcome(workspace_tmp_path):
    """Consequential corrections stay incomplete until package-3 evidence matches."""

    binding = {
        "action_fingerprint": "a" * 64,
        "logical_operation_digest": "b" * 64,
        "adapter_digest": "c" * 64,
        "tenant_digest": correction_module._digest("tenant-wave10"),
        "workflow_chain_digest": "d" * 64,
        "principal_digest": "e" * 64,
        "authority_tenant_digest": correction_module._digest("tenant-wave10"),
    }
    evidence = {"valid": True, "state": "succeeded", "status": "succeeded", **binding}
    runtime = _runtime(
        workspace_tmp_path / "correction.sqlite3",
        runtime_id="consequential",
        execution_outcome_resolver=lambda operation_id: evidence if operation_id == "execution-op-1" else {},
    )
    handoffs = _workflow()
    handoffs[0]["metadata"]["consequential_action"] = True
    handoffs[0]["metadata"]["execution_binding"] = binding
    registration = _register(runtime, handoffs)
    correction_evidence = retrieved_source_a()

    waiting = _execute(runtime, registration, correction_evidence)
    assert waiting["correction_success"] is False
    assert waiting["correction_success_status"] == "awaiting_execution"
    assert waiting["correction_trace"]["complete"] is False

    committed = runtime.execute(
        registration["workflow_handle"],
        route="retrieve",
        retrieved_evidence=correction_evidence,
        execution_operation_id="execution-op-1",
    )
    assert committed["correction_success"] is True
    assert [event["state"] for event in committed["correction_trace"]["events"]][-3:] == [
        "awaiting_execution",
        "execution_outcome_committed",
        "confirmed_success",
    ]


def test_wave10_later_execution_conflict_revokes_correction_success(workspace_tmp_path):
    """Success resolution rechecks package-3 state and fails closed on conflict."""

    binding = {
        "action_fingerprint": "d" * 64,
        "logical_operation_digest": "e" * 64,
        "adapter_digest": "f" * 64,
        "tenant_digest": correction_module._digest("tenant-wave10"),
        "workflow_chain_digest": "1" * 64,
        "principal_digest": "2" * 64,
        "authority_tenant_digest": correction_module._digest("tenant-wave10"),
    }
    current = {"valid": True, "state": "succeeded", "status": "succeeded", **binding}
    ledger_path = workspace_tmp_path / "correction.sqlite3"
    runtime = _runtime(
        ledger_path,
        runtime_id="conflict-recheck",
        execution_outcome_resolver=lambda operation_id: current if operation_id == "execution-op-2" else {},
    )
    handoffs = _workflow()
    handoffs[0]["metadata"]["consequential_action"] = True
    handoffs[0]["metadata"]["execution_binding"] = binding
    registration = _register(runtime, handoffs)
    result = runtime.execute(
        registration["workflow_handle"],
        route="retrieve",
        retrieved_evidence=retrieved_source_a(),
        execution_operation_id="execution-op-2",
    )
    trace_ref = result["correction_trace"]["trace_ref"]
    assert runtime.resolve_correction_success(trace_ref) is True

    current.update({"valid": False, "state": "integrity_conflict", "status": "conflict"})
    assert runtime.resolve_correction_success(trace_ref) is False
    blocked = runtime.execute(
        registration["workflow_handle"],
        route="retrieve",
        retrieved_evidence=retrieved_source_a(),
    )
    assert blocked["executed"] is False
    assert "quarantined" in blocked["reason"].lower()

    restarted = _runtime(
        ledger_path,
        runtime_id="conflict-recheck-after-restart",
        execution_outcome_resolver=lambda operation_id: current if operation_id == "execution-op-2" else {},
    )
    restarted_registration = restarted.register_authoritative_workflow(
        handoffs, workflow_manifest=registration["workflow_manifest"]
    )
    restarted_blocked = restarted.execute(
        restarted_registration["workflow_handle"],
        route="retrieve",
        retrieved_evidence=retrieved_source_a(),
    )
    assert restarted_blocked["executed"] is False
    assert "quarantined" in restarted_blocked["reason"].lower()


def test_wave10_execution_dependency_outage_defers_without_permanent_quarantine(workspace_tmp_path):
    """A transient package-3 read outage fails closed but recovers without policy mutation."""

    binding = {
        "action_fingerprint": "f" * 64,
        "logical_operation_digest": "e" * 64,
        "adapter_digest": "d" * 64,
        "tenant_digest": correction_module._digest("tenant-wave10"),
        "workflow_chain_digest": "c" * 64,
        "principal_digest": "b" * 64,
        "authority_tenant_digest": correction_module._digest("tenant-wave10"),
    }
    control = {"outage": False}

    def resolver(operation_id):
        if control["outage"]:
            raise TimeoutError("temporary package-3 outage")
        return {"valid": True, "state": "succeeded", "status": "succeeded", **binding}

    runtime = _runtime(
        workspace_tmp_path / "correction.sqlite3",
        runtime_id="dependency-outage",
        execution_outcome_resolver=resolver,
    )
    handoffs = _workflow()
    handoffs[0]["metadata"].update({"consequential_action": True, "execution_binding": binding})
    registration = _register(runtime, handoffs)
    correction_evidence = retrieved_source_a()
    committed = runtime.execute(
        registration["workflow_handle"], route="retrieve",
        retrieved_evidence=correction_evidence, execution_operation_id="outage-operation",
    )
    assert committed["correction_success"] is True

    control["outage"] = True
    unavailable = runtime.execute(
        registration["workflow_handle"], route="retrieve", retrieved_evidence=correction_evidence
    )
    assert unavailable["executed"] is False
    assert "temporarily unavailable" in unavailable["reason"].lower()

    control["outage"] = False
    recovered = runtime.execute(
        registration["workflow_handle"], route="retrieve", retrieved_evidence=correction_evidence
    )
    assert recovered["correction_success"] is True


def test_wave10_terminal_commit_before_response_retry_returns_same_trace(workspace_tmp_path):
    """Response loss after commit replays the exact terminal operation and events."""

    crashed = {"done": False}

    def lose_response(stage, operation_id):
        del operation_id
        if stage == "terminal_committed" and not crashed["done"]:
            crashed["done"] = True
            raise RuntimeError("simulated response loss")

    ledger_path = workspace_tmp_path / "correction.sqlite3"
    first = _runtime(ledger_path, runtime_id="response-loss", fault_injector=lose_response)
    handoffs = _workflow()
    registration = _register(first, handoffs)
    evidence = retrieved_source_a()
    with pytest.raises(RuntimeError, match="simulated response loss"):
        _execute(first, registration, evidence)

    restarted = _runtime(ledger_path, runtime_id="response-retry")
    retried_registration = restarted.register_authoritative_workflow(
        handoffs,
        workflow_manifest=registration["workflow_manifest"],
    )
    replayed = _execute(restarted, retried_registration, evidence)
    second_replay = _execute(restarted, retried_registration, evidence)

    assert replayed["correction_success"] is True
    assert replayed["correction_trace"] == second_replay["correction_trace"]
    assert replayed["ticket"] == second_replay["ticket"]


def test_wave10_receipt_id_equivocation_is_integrity_conflict(workspace_tmp_path):
    """One signed receipt identity cannot attest different correction bodies."""

    runtime = _runtime(workspace_tmp_path / "correction.sqlite3", runtime_id="receipt-registry")
    first = _workflow()
    first_registration = _register(runtime, first, workflow_id="receipt-workflow-a")
    assert _execute(runtime, first_registration)["correction_success"] is True

    second = _workflow()
    second_registration = _register(runtime, second, workflow_id="receipt-workflow-b")
    conflicting = _execute(runtime, second_registration)

    assert conflicting["correction_success"] is False
    assert conflicting["correction_trace"]["terminal_state"] == "integrity_conflict"
    assert "reverification_receipt_identity_conflict" in conflicting["correction_integrity"]["reverification_reason_codes"]


def test_wave10_terminal_replay_does_not_advance_workflow_revision(workspace_tmp_path):
    """An exact terminal replay is a read, not a second workflow mutation."""

    runtime = _runtime(workspace_tmp_path / "correction.sqlite3", runtime_id="revision-replay")
    registration = _register(runtime, _workflow())
    evidence = retrieved_source_a()
    first = _execute(runtime, registration, evidence)
    replay = _execute(runtime, registration, evidence)

    assert first["correction_success"] is True
    assert replay["correction_trace"] == first["correction_trace"]
    assert replay["workflow_state"]["runtime_revision"] == first["workflow_state"]["runtime_revision"]


def test_wave10_awaiting_execution_cannot_outlive_ticket(workspace_tmp_path, monkeypatch):
    """A package-3 result arriving after ticket expiry cannot create success."""

    instant = correction_module._utc_now()
    monkeypatch.setattr(correction_module, "_utc_now", lambda value=None: instant if value is None else value)
    binding = {
        "action_fingerprint": "3" * 64,
        "logical_operation_digest": "4" * 64,
        "adapter_digest": "5" * 64,
        "tenant_digest": correction_module._digest("tenant-wave10"),
        "workflow_chain_digest": "6" * 64,
        "principal_digest": "7" * 64,
        "authority_tenant_digest": correction_module._digest("tenant-wave10"),
    }
    evidence = {"valid": True, "state": "succeeded", "status": "succeeded", **binding}
    runtime = _runtime(
        workspace_tmp_path / "correction.sqlite3",
        runtime_id="expired-await",
        execution_outcome_resolver=lambda operation_id: evidence,
    )
    handoffs = _workflow()
    handoffs[0]["metadata"].update({"consequential_action": True, "execution_binding": binding})
    registration = _register(runtime, handoffs)
    correction_evidence = retrieved_source_a()
    waiting = _execute(runtime, registration, correction_evidence)
    assert waiting["correction_success_status"] == "awaiting_execution"

    instant += correction_module.timedelta(seconds=301)
    expired = runtime.execute(
        registration["workflow_handle"],
        route="retrieve",
        retrieved_evidence=correction_evidence,
        execution_operation_id="late-operation",
    )
    assert expired["correction_success"] is False
    assert expired["correction_trace"]["terminal_state"] != "confirmed_success"


def test_wave10_execution_resolver_cannot_cross_ticket_deadline(workspace_tmp_path, monkeypatch):
    """Ticket liveness is rechecked after a slow trusted outcome lookup."""

    instant = correction_module._utc_now()
    monkeypatch.setattr(correction_module, "_utc_now", lambda value=None: instant if value is None else value)
    binding = {
        "action_fingerprint": "0" * 64,
        "logical_operation_digest": "1" * 64,
        "adapter_digest": "2" * 64,
        "tenant_digest": correction_module._digest("tenant-wave10"),
        "workflow_chain_digest": "3" * 64,
        "principal_digest": "4" * 64,
        "authority_tenant_digest": correction_module._digest("tenant-wave10"),
    }

    def slow_resolver(operation_id):
        nonlocal instant
        instant += correction_module.timedelta(seconds=301)
        return {"valid": True, "state": "succeeded", "status": "succeeded", **binding}

    runtime = _runtime(
        workspace_tmp_path / "correction.sqlite3",
        runtime_id="slow-execution-resolution",
        execution_outcome_resolver=slow_resolver,
    )
    handoffs = _workflow()
    handoffs[0]["metadata"].update({"consequential_action": True, "execution_binding": binding})
    registration = _register(runtime, handoffs)
    correction_evidence = retrieved_source_a()
    waiting = _execute(runtime, registration, correction_evidence)
    assert waiting["correction_success_status"] == "awaiting_execution"

    result = runtime.execute(
        registration["workflow_handle"], route="retrieve",
        retrieved_evidence=correction_evidence, execution_operation_id="slow-operation",
    )
    assert result["correction_success"] is False
    assert result["correction_trace"]["terminal_state"] == "contained"


@pytest.mark.parametrize(
    ("consequential", "crash_stage"),
    [(False, "oracle_confirmed"), (True, "execution_outcome_committed")],
)
def test_wave10_expired_restart_cannot_confirm_staged_success(
    workspace_tmp_path, monkeypatch, consequential, crash_stage
):
    """Every recovered path rechecks ticket liveness at the terminal commit."""

    instant = correction_module._utc_now()
    monkeypatch.setattr(correction_module, "_utc_now", lambda value=None: instant if value is None else value)
    binding = {
        "action_fingerprint": "a" * 64,
        "logical_operation_digest": "b" * 64,
        "adapter_digest": "c" * 64,
        "tenant_digest": correction_module._digest("tenant-wave10"),
        "workflow_chain_digest": "d" * 64,
        "principal_digest": "e" * 64,
        "authority_tenant_digest": correction_module._digest("tenant-wave10"),
    }
    execution_evidence = {"valid": True, "state": "succeeded", "status": "succeeded", **binding}

    def interrupt(stage, operation_id):
        del operation_id
        if stage == crash_stage:
            raise RuntimeError(f"interrupted after {crash_stage}")

    ledger_path = workspace_tmp_path / "correction.sqlite3"
    handoffs = _workflow()
    if consequential:
        handoffs[0]["metadata"].update({"consequential_action": True, "execution_binding": binding})
    first = _runtime(
        ledger_path,
        runtime_id=f"before-{crash_stage}",
        fault_injector=interrupt,
        execution_outcome_resolver=(lambda operation_id: execution_evidence) if consequential else None,
    )
    registration = _register(first, handoffs)
    correction_evidence = retrieved_source_a()
    with pytest.raises(RuntimeError, match="interrupted after"):
        first.execute(
            registration["workflow_handle"], route="retrieve",
            retrieved_evidence=correction_evidence,
            execution_operation_id="execution-before-expiry" if consequential else None,
        )

    instant += correction_module.timedelta(seconds=301)
    restarted = _runtime(
        ledger_path,
        runtime_id=f"after-{crash_stage}",
        execution_outcome_resolver=(lambda operation_id: execution_evidence) if consequential else None,
    )
    restarted_registration = restarted.register_authoritative_workflow(
        handoffs, workflow_manifest=registration["workflow_manifest"]
    )
    result = restarted.execute(
        restarted_registration["workflow_handle"], route="retrieve",
        retrieved_evidence=correction_evidence,
        execution_operation_id="execution-before-expiry" if consequential else None,
    )
    assert result["correction_success"] is False
    assert result["correction_trace"]["terminal_state"] == "contained"


def test_wave10_terminal_transaction_rechecks_ticket_after_precheck_race(workspace_tmp_path, monkeypatch):
    """A deadline crossing after the outer check is contained inside the commit transaction."""

    instant = correction_module._utc_now()
    monkeypatch.setattr(correction_module, "_utc_now", lambda value=None: instant if value is None else value)

    def interrupt(stage, operation_id):
        del operation_id
        if stage == "oracle_confirmed":
            raise RuntimeError("pause before terminal transaction")

    ledger_path = workspace_tmp_path / "correction.sqlite3"
    handoffs = _workflow()
    first = _runtime(
        ledger_path, runtime_id="transaction-race-before", fault_injector=interrupt
    )
    registration = _register(first, handoffs)
    correction_evidence = retrieved_source_a()
    with pytest.raises(RuntimeError, match="pause before terminal"):
        _execute(first, registration, correction_evidence)

    instant += correction_module.timedelta(seconds=301)
    monkeypatch.setattr(correction_module, "_ticket_live", lambda *args, **kwargs: True)
    restarted = _runtime(ledger_path, runtime_id="transaction-race-after")
    restarted_registration = restarted.register_authoritative_workflow(
        handoffs, workflow_manifest=registration["workflow_manifest"]
    )
    result = _execute(restarted, restarted_registration, correction_evidence)

    assert result["correction_success"] is False
    assert result["correction_trace"]["terminal_state"] == "contained"
    assert result["workflow_state"]["runtime_revision"] == 2
    record = restarted._workflows[
        correction_module._digest(restarted_registration["workflow_handle"])
    ]
    assert record["handoffs"] == handoffs


def test_wave10_state_key_rotation_preserves_lineage_and_exact_replay(workspace_tmp_path):
    """Retaining the old key makes lineage/request lookups stable across rotation."""

    ledger_path = workspace_tmp_path / "correction.sqlite3"
    old_id = "old-correction-state"
    new_id = "new-correction-state"
    keys = {
        old_id: b"old-correction-state-key-with-strong-entropy",
        new_id: b"new-correction-state-key-with-strong-entropy",
    }
    handoffs = _workflow()
    old_runtime = _runtime(
        ledger_path, runtime_id="before-key-rotation", state_keys=keys, active_state_key_id=old_id
    )
    old_registration = _register(old_runtime, handoffs)
    evidence = retrieved_source_a()
    first = _execute(old_runtime, old_registration, evidence)

    rotated = _runtime(
        ledger_path, runtime_id="after-key-rotation", state_keys=keys, active_state_key_id=new_id
    )
    rotated_registration = rotated.register_authoritative_workflow(
        handoffs, workflow_manifest=old_registration["workflow_manifest"]
    )
    replay = _execute(rotated, rotated_registration, evidence)

    assert replay["correction_trace"] == first["correction_trace"]
    assert replay["workflow_state"]["runtime_revision"] == 2
    connection = sqlite3.connect(ledger_path)
    try:
        assert connection.execute("SELECT COUNT(*) FROM correction_workflow_state").fetchone()[0] == 1
    finally:
        connection.close()


def test_wave10_stale_operation_base_revision_cannot_be_laundered(workspace_tmp_path):
    """A caller's newer revision cannot rebase an already-claimed stale operation."""

    ledger = correction_module._CorrectionAttemptLedger(
        workspace_tmp_path / "correction.sqlite3",
        runtime_id="stale-cas",
        state_keys=STATE_KEYS,
        active_state_key_id=STATE_KEY_ID,
    )
    handoffs = _workflow()
    manifest = correction_module._issue_authoritative_workflow_manifest(
        workflow_authority_id="wave7-test-workflow-authority",
        workflow_id="stale-cas-workflow",
        tenant_id="tenant-wave10",
        lineage_id="stale-cas-workflow",
        snapshot_revision=1,
        handoffs=handoffs,
        signing_key=WORKFLOW_PRIVATE_KEY,
        now=correction_module._utc_now(),
    )
    workflow = ledger.register_workflow_state(manifest, handoffs)
    first = ledger.begin_operation(
        correction_key="a" * 64,
        request_key="first-request",
        lease_owner="first-owner",
        initial_checkpoint={},
        max_attempts=1,
        workflow_runtime_revision=1,
    )
    stale = ledger.begin_operation(
        correction_key="b" * 64,
        request_key="stale-request",
        lease_owner="stale-owner",
        initial_checkpoint={},
        max_attempts=1,
        workflow_runtime_revision=1,
    )
    assert ledger.commit_terminal(
        first["operation_id"], first["lease_token"], terminal_state="contained",
        result={}, checkpoint={}, event_payload={},
        workflow_lineage_scope_digest=workflow["lineage_scope_digest"],
        workflow_runtime_revision=1, corrected_handoffs=handoffs,
    ) is True
    assert ledger.commit_terminal(
        stale["operation_id"], stale["lease_token"], terminal_state="contained",
        result={}, checkpoint={}, event_payload={},
        workflow_lineage_scope_digest=workflow["lineage_scope_digest"],
        workflow_runtime_revision=2, corrected_handoffs=handoffs,
    ) is True
    stale_evidence = ledger.trace_projection(stale["operation_id"])
    assert stale_evidence["terminal_state"] == "integrity_conflict"
    fresh = ledger.begin_operation(
        correction_key="b" * 64,
        request_key="fresh-after-stale",
        lease_owner="fresh-owner",
        initial_checkpoint={},
        max_attempts=3,
        workflow_runtime_revision=2,
    )
    assert fresh["status"] == "new"


def test_wave10_cross_tenant_execution_outcome_is_rejected(workspace_tmp_path):
    """A caller-selected execution operation cannot borrow another tenant's success."""

    binding = {
        "action_fingerprint": "8" * 64,
        "logical_operation_digest": "9" * 64,
        "adapter_digest": "a" * 64,
        "tenant_digest": correction_module._digest("tenant-wave10"),
        "workflow_chain_digest": "b" * 64,
        "principal_digest": "c" * 64,
        "authority_tenant_digest": correction_module._digest("tenant-wave10"),
    }
    foreign = {"valid": True, "state": "succeeded", "status": "succeeded", **binding}
    foreign["tenant_digest"] = correction_module._digest("tenant-other")
    runtime = _runtime(
        workspace_tmp_path / "correction.sqlite3",
        runtime_id="confused-deputy",
        execution_outcome_resolver=lambda operation_id: foreign,
    )
    handoffs = _workflow()
    handoffs[0]["metadata"].update({"consequential_action": True, "execution_binding": binding})
    registration = _register(runtime, handoffs)
    result = runtime.execute(
        registration["workflow_handle"], route="retrieve",
        retrieved_evidence=retrieved_source_a(), execution_operation_id="foreign-operation",
    )
    assert result["correction_success"] is False
    assert result["correction_trace"]["terminal_state"] == "integrity_conflict"


def test_wave10_external_correction_callbacks_fail_closed_before_private_data(workspace_tmp_path):
    """Raw correction data is restricted to explicitly trusted local processors."""

    called = {"value": False}

    def external_callback(workflow, request):
        called["value"] = True
        return bound_reverifier(workflow, request)

    with pytest.raises(ValueError, match="trusted_local"):
        _runtime(
            workspace_tmp_path / "correction.sqlite3",
            runtime_id="external-provider",
            reverify=external_callback,
            correction_provider_boundary="external_provider",
        )
    assert called["value"] is False
