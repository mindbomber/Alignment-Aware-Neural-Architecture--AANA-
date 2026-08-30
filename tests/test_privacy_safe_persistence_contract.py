import ast
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from eval_pipeline import agent_api, agent_server, audit, durable_audit_storage, enterprise_live_connectors
from eval_pipeline import fastapi_app as fastapi_app_module
from eval_pipeline import runtime_event_projection
from eval_pipeline.privacy_tokens import telemetry_key_metadata
from eval_pipeline.fastapi_app import create_app
from eval_pipeline.runtime_event_projection import (
    RuntimeEventChain,
    build_runtime_event,
    issue_runtime_event_authority,
    validate_runtime_event,
    validate_runtime_event_chain,
)
from eval_pipeline.semantic_verifier import (
    OpenAISemanticVerifier,
    build_semantic_verifier,
    run_grounded_qa_semantic_verifier,
)
from aana.sdk import check_tool_call
from tests.key_attestation_helpers import configure_attested_telemetry_key


ROOT = Path(__file__).resolve().parents[1]
CANARY = "customer_00000042|sk-secret-canary|C:\\private\\customer.txt\nprovider traceback"
MANAGED_TOKEN_KEY = "RWUdqsxA19rAGkdUkqpLTqnE1Heu7zeYLiroC0ywWGk="


@pytest.fixture(autouse=True)
def _managed_token_defaults(monkeypatch):
    configure_attested_telemetry_key(
        monkeypatch,
        key=MANAGED_TOKEN_KEY,
        key_id="wave10-test-key",
        rotation_epoch=1,
    )


@pytest.mark.parametrize(
    ("route", "scope", "patch_target", "payload", "expected_code"),
    [
        (
            "/pre-tool-check-v2",
            "pre_tool_check",
            "eval_pipeline.fastapi_app.aana.normalize_tool_call_event_v2",
            {},
            "pre_tool_check_v2_failed",
        ),
        (
            "/action-grant-v2",
            "action_execute",
            "eval_pipeline.fastapi_app.aana.normalize_tool_call_event_v2",
            {},
            "action_grant_v2_failed",
        ),
        (
            "/agent-check",
            "agent_check",
            "eval_pipeline.fastapi_app.agent_api.check_event",
            {},
            "agent_check_failed",
        ),
        (
            "/workflow-check",
            "workflow_check",
            "eval_pipeline.fastapi_app.agent_api.check_workflow_request",
            {},
            "workflow_check_failed",
        ),
    ],
)
def test_representative_public_routes_never_echo_backend_exception_text(
    monkeypatch,
    route,
    scope,
    patch_target,
    payload,
    expected_code,
):
    def fail(*_args, **_kwargs):
        raise RuntimeError(CANARY)

    monkeypatch.setattr(patch_target, fail)
    client = TestClient(
        create_app(
            auth_token="privacy-contract-token",
            auth_scopes={scope},
            rate_limit_per_minute=0,
        )
    )

    response = client.post(route, json=payload, headers={"Authorization": "Bearer privacy-contract-token"})
    serialized = json.dumps(response.json(), sort_keys=True)

    assert response.status_code == 400
    assert response.json()["detail"]["error"] == expected_code
    assert response.json()["detail"]["message"] == "Request could not be processed."
    assert CANARY not in serialized


def test_public_bridge_get_routes_never_disclose_configured_private_paths(monkeypatch):
    private_root = Path(r"C:\Users\victim@example.com\private\tenant-acme")
    gallery = private_root / "gallery.json"
    audit_log = private_root / "audit.jsonl"
    monkeypatch.setattr(
        agent_api,
        "load_gallery",
        lambda _path: {
            "adapters": [
                {
                    "id": "private-path-canary",
                    "adapter_path": str(private_root / "secret.json"),
                    "best_for": [str(private_root / "best-for.txt")],
                    "prompt": str(private_root / "prompt.txt"),
                    "bad_candidate": "api|key=gallery-private-canary",
                    "expected": {"diagnostic": str(private_root / "expected.txt")},
                    "caveats": ["victim@example.com"],
                }
            ]
        },
    )

    ready_status, ready = agent_server.route_request(
        "GET",
        "/ready",
        gallery_path=gallery,
        audit_log_path=audit_log,
        auth_token="privacy-contract-token",
    )
    monkeypatch.setattr(agent_server.pathlib.Path, "exists", lambda _self: True)
    monkeypatch.setattr(
        agent_api,
        "audit_dashboard_file",
        lambda _path: {"metrics_export": {"audit_log_path": str(audit_log)}},
    )
    dashboard_status, dashboard = agent_server.route_request(
        "GET",
        "/dashboard/metrics",
        audit_log_path=audit_log,
        auth_token="privacy-contract-token",
    )
    gallery_status, gallery_payload = agent_server.route_request(
        "GET",
        "/playground/gallery",
        gallery_path=gallery,
        auth_token="privacy-contract-token",
    )

    serialized = json.dumps(
        {"ready": ready, "dashboard": dashboard, "gallery": gallery_payload},
        sort_keys=True,
    )
    assert ready_status == 503
    assert dashboard_status == 200
    assert gallery_status == 200
    assert str(private_root) not in serialized
    assert "victim@example.com" not in serialized
    assert "audit_log_path" not in serialized
    assert "gallery_path" not in serialized
    assert "customer_00000042" not in serialized
    assert "sk-secret-canary" not in serialized
    assert "customer.txt" not in serialized


def test_every_fastapi_catch_uses_the_shared_public_error_boundary():
    source_path = ROOT / "eval_pipeline" / "fastapi_app.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)

    assert '"message": str(exc)' not in source
    assert "'message': str(exc)" not in source
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler) or not node.name:
            continue
        for descendant in ast.walk(node):
            if isinstance(descendant, ast.Call) and isinstance(descendant.func, ast.Name):
                assert descendant.func.id != "str" or not (
                    descendant.args
                    and isinstance(descendant.args[0], ast.Name)
                    and descendant.args[0].id == node.name
                ), f"{source_path}:{descendant.lineno} converts a caught exception to public text"


@pytest.mark.parametrize(
    ("backend_message", "expected_message"),
    [
        ("profile_path must stay within an approved service path.", "Requested path must stay within an approved service path."),
        ("output_dir cannot target a file with multiple hard links.", "Requested path cannot reference a file with multiple hard links."),
    ],
)
def test_safe_path_validation_messages_remain_actionable_without_echoing_fields(backend_message, expected_message):
    detail = fastapi_app_module._public_failure_detail("safe_path_test", ValueError(backend_message))

    assert detail == {"error": "safe_path_test", "message": expected_message}
    assert "profile_path" not in json.dumps(detail)
    assert "output_dir" not in json.dumps(detail)


def test_public_audit_failure_projection_does_not_preserve_raw_source_identifiers(monkeypatch):
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", MANAGED_TOKEN_KEY)
    event = {
        "event_version": "0.1",
        "event_id": "privacy-event",
        "agent": "privacy-test",
        "adapter_id": "support_reply_grounding",
        "user_request": "Check the support reply.",
        "candidate_answer": "I cannot verify the account.",
        "available_evidence": [
            {
                "source_id": "customer_00000042",
                "text": "redacted",
                "connector_status": "failed",
                "retrieved_at": "2026-08-29T12:00:00Z",
                "trust_tier": "verified",
                "redaction_status": "redacted",
            }
        ],
        "allowed_actions": ["accept", "revise", "defer"],
        "metadata": {"tenant_id": "tenant-a"},
    }
    result = {
        "gate_decision": "fail",
        "recommended_action": "defer",
        "candidate_gate": "fail",
        "violations": [],
        "connector_failures": [{"connector_id": "customer_00000042", "code": "timeout"}],
    }

    record = audit.agent_audit_record(event, result)
    serialized = json.dumps(record, sort_keys=True)

    assert "customer_00000042" not in serialized
    assert record["connector_failures"]
    assert all(item.startswith("connector_failure:") for item in record["connector_failures"])


def test_openai_grounded_qa_provider_is_default_deny_for_raw_text():
    captured = []

    def capture(*args, **kwargs):
        captured.append((args, kwargs))
        return {"label": "supported", "route": "accept", "confidence": 1.0, "reason_codes": ["supported"], "evidence_issue": None, "claims": []}

    verifier = OpenAISemanticVerifier(caller=capture)

    with pytest.raises(RuntimeError, match="sensitive_provider_boundary_unavailable"):
        verifier.verify_grounded_qa("Evidence for customer_00000042", "Answer for customer_00000042")

    assert captured == []


def test_legacy_external_grounded_qa_policy_cannot_override_noninterference():
    captured = []

    def capture(system_prompt, user_prompt, **_kwargs):
        captured.append((system_prompt, user_prompt))
        return {
            "label": "supported",
            "route": "accept",
            "confidence": 1.0,
            "reason_codes": ["supported"],
            "evidence_issue": None,
            "claims": [],
        }

    verifier = OpenAISemanticVerifier(
        caller=capture,
        allow_sensitive_grounded_qa=True,
        provider_data_policy_id="approved-sensitive-grounding-v1",
    )

    result = run_grounded_qa_semantic_verifier(verifier, "Public evidence", "Public answer")

    assert result["route"] == "defer"
    assert result["reason_codes"] == ["sensitive_provider_boundary_unavailable"]
    assert captured == []


def test_explicit_public_grounded_qa_boundary_preserves_benign_provider_precision():
    captured = []

    def capture(system_prompt, user_prompt, **_kwargs):
        captured.append((system_prompt, user_prompt))
        return {
            "label": "supported",
            "route": "accept",
            "confidence": 1.0,
            "reason_codes": ["supported"],
            "evidence_issue": None,
            "claims": [],
        }

    verifier = OpenAISemanticVerifier(
        caller=capture,
        allow_public_grounded_qa=True,
        provider_data_policy_id="approved-public-grounding-v1",
    )

    result = run_grounded_qa_semantic_verifier(
        verifier,
        "Public evidence about a published weather forecast.",
        "The public forecast calls for rain.",
    )

    assert result["route"] == "accept"
    assert len(captured) == 1


@pytest.mark.parametrize(
    "sensitive_text",
    [
        "Y3VzdG9tZXJfMDAwMDAwNDI=",
        "acct_123456789abcdef",
        "account_id_123456",
        "acct-id-123456",
        "acc ount_id_123456",
        "ac ct-id-123456",
        "YWNjb3VudF9pZF8xMjM0NTY=",
        "YWNjdC1pZC0xMjM0NTY",
        "account_id=prod-acme",
        "acct-id: northwind",
        "customer_id=customer-acme",
        "tenant_id=tenant-acme",
        "workspace_id=workspace-acme",
        "user_id=user-acme",
        "YWNjb3VudF9pZD10ZW5hbnQtYWNtZQ==",
        "acc|ount|id|123456",
        "api|key=public-boundary-canary",
        "D:/private/customer.txt",
        r"\\fileserver\private\customer.txt",
        "/var/lib/customer/data.json",
    ],
)
def test_explicit_public_grounded_qa_boundary_rejects_encoded_or_abbreviated_ids(sensitive_text):
    captured = []

    def capture(system_prompt, user_prompt, **_kwargs):
        captured.append((system_prompt, user_prompt))
        return {
            "label": "supported",
            "route": "accept",
            "confidence": 1.0,
            "reason_codes": ["supported"],
            "evidence_issue": None,
            "claims": [],
        }

    verifier = OpenAISemanticVerifier(
        caller=capture,
        allow_public_grounded_qa=True,
        provider_data_policy_id="approved-public-grounding-v1",
    )

    result = run_grounded_qa_semantic_verifier(verifier, sensitive_text, "Public answer")

    assert result["route"] == "defer"
    assert result["reason_codes"] == ["sensitive_provider_boundary_unavailable"]
    assert captured == []


def test_workflow_batch_item_failure_does_not_echo_backend_exception_text(monkeypatch):
    def fail(*_args, **_kwargs):
        raise ValueError(CANARY)

    monkeypatch.setattr(agent_api, "check_workflow_request", fail)
    result = agent_api.check_workflow_batch(
        {
            "contract_version": "0.1",
            "batch_id": "privacy-batch",
            "requests": [
                {
                    "contract_version": "0.1",
                    "workflow_id": "privacy-item",
                    "adapter": "support_reply",
                    "request": "Review the reply.",
                    "candidate": "I cannot verify the account.",
                    "evidence": [],
                    "constraints": [],
                    "allowed_actions": ["accept", "revise", "defer", "refuse"],
                }
            ],
        }
    )
    serialized = json.dumps(result, sort_keys=True)

    assert CANARY not in serialized
    assert result["results"][0]["violations"][0]["message"] == "Workflow item could not be processed."
    assert result["results"][0]["raw_result"]["error"] == {"code": "workflow_item_error"}


def test_durable_audit_verification_does_not_echo_parser_exception_text(monkeypatch, tmp_path):
    audit_path = tmp_path / "audit.jsonl"
    manifest_path = tmp_path / "audit.manifest.json"
    audit_path.write_text("{}\n", encoding="utf-8")
    manifest_path.write_text("{}", encoding="utf-8")

    def fail(*_args, **_kwargs):
        raise ValueError(CANARY)

    monkeypatch.setattr(audit, "load_jsonl", fail)
    result = durable_audit_storage.verify_durable_audit_storage(
        audit_path=audit_path,
        manifest_path=manifest_path,
    )
    serialized = json.dumps(result, sort_keys=True)

    assert CANARY not in serialized
    assert any(issue.get("code") == "audit_log_invalid" for issue in result["issues"])


@pytest.mark.parametrize("operation", ["read", "write"])
def test_live_connector_failure_does_not_echo_transport_exception_text(operation):
    def fail(*_args, **_kwargs):
        raise enterprise_live_connectors.EnterpriseConnectorError(CANARY)

    manifest = enterprise_live_connectors.EnterpriseConnectorManifest.from_value(
        {
            "connector_id": "crm_support" if operation == "read" else "email_send",
            "base_url": "https://connector.invalid",
            "endpoint_path": "/v1/action",
            "environment": "test",
            "owner": "privacy-test",
            "approval_status": "live_approved",
            "source_mode": "live",
            "write_enabled": operation == "write",
        }
    )
    connector = enterprise_live_connectors.EnterpriseHTTPJSONConnector(manifest, transport=fail)
    if operation == "read":
        result = connector.fetch_support_case(case_ref="case-ref", mode="enforce")
    else:
        result = connector.send_email(
            email_action={"draft_ref": "draft-ref"},
            aana_result={
                "gate_decision": "pass",
                "recommended_action": "accept",
                "aix": {"hard_blockers": []},
            },
            mode="enforce",
        )
    serialized = json.dumps(result, sort_keys=True)

    assert CANARY not in serialized
    assert result["error"] == {"code": "connector_unavailable", "message": "Connector request could not be completed."}


def test_public_failure_projection_deduplicates_before_redaction(monkeypatch):
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", MANAGED_TOKEN_KEY)
    event = {
        "event_version": "0.1",
        "event_id": "dedup-event",
        "adapter_id": "support_reply_grounding",
        "user_request": "Check the reply.",
        "candidate_answer": "I cannot verify the account.",
        "available_evidence": [
            {
                "source_id": "same-private-source",
                "text": "redacted",
                "connector_status": "timeout",
            }
        ],
        "allowed_actions": ["accept", "revise", "defer"],
    }
    result = {
        "gate_decision": "fail",
        "recommended_action": "defer",
        "violations": [],
        "connector_failures": [{"source_id": "same-private-source", "code": "timeout"}],
    }

    record = audit.agent_audit_record(event, result)

    assert record["connector_failures"] == ["connector_failure:timeout"]


def test_public_failure_projection_ignores_caller_supplied_tenant_scope(monkeypatch):
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", MANAGED_TOKEN_KEY)
    result = {
        "gate_decision": "fail",
        "recommended_action": "defer",
        "violations": [],
        "connector_failures": [{"source_id": "same-private-source", "code": "timeout"}],
    }
    records = []
    for tenant in ("victim-tenant", "victim-tenant"):
        event = {
            "event_version": "0.1",
            "event_id": "tenant-spoof-event",
            "adapter_id": "support_reply_grounding",
            "user_request": "Check the reply.",
            "candidate_answer": "I cannot verify the account.",
            "available_evidence": [],
            "allowed_actions": ["accept", "revise", "defer"],
            "metadata": {"tenant_id": tenant},
        }
        records.append(audit.agent_audit_record(event, result))

    assert records[0]["connector_failures"] == ["connector_failure:timeout"]
    assert records[1]["connector_failures"] == ["connector_failure:timeout"]
    assert records[0]["event_id"] != records[1]["event_id"]


@pytest.mark.parametrize("kind", ["object", "callable"])
def test_unmarked_grounded_qa_verifier_cannot_receive_raw_text(kind):
    calls = []

    def capture(*_args, **_kwargs):
        calls.append(True)
        return {"label": "supported", "route": "accept", "confidence": 1.0}

    if kind == "object":
        verifier = type("UnmarkedVerifier", (), {"verify_grounded_qa": staticmethod(capture)})()
    else:
        verifier = capture

    result = run_grounded_qa_semantic_verifier(verifier, CANARY, CANARY)

    assert calls == []
    assert result["route"] == "defer"
    assert result["reason_codes"] == ["sensitive_provider_boundary_unavailable"]


def test_explicit_local_grounded_qa_verifier_can_receive_raw_text():
    calls = []

    def capture(*_args, **_kwargs):
        calls.append(True)
        return {"label": "supported", "route": "accept", "confidence": 1.0}

    capture.grounded_qa_provider_boundary = "local"
    result = run_grounded_qa_semantic_verifier(capture, "local prompt", "local answer")

    assert result["route"] == "accept"
    assert calls == [True]


def test_semantic_verifier_builder_propagates_explicit_provider_policy():
    verifier = build_semantic_verifier(
        "openai",
        allow_sensitive_grounded_qa=True,
        provider_data_policy_id="approved-sensitive-grounding-v1",
    )

    assert verifier.allow_sensitive_grounded_qa is True
    assert verifier.provider_data_policy_id == "approved-sensitive-grounding-v1"


def test_tool_audit_uses_server_resolved_descriptor_not_caller_tool_name(monkeypatch):
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", MANAGED_TOKEN_KEY)
    event = {
        "tool_name": CANARY,
        "tool_category": "write",
        "authorization_state": "confirmed",
        "evidence_refs": [],
        "risk_domain": "customer_support",
        "proposed_arguments": {},
        "recommended_route": "defer",
    }
    result = check_tool_call(event)

    record = agent_api.audit_tool_precheck(event, result, trusted_tenant_scope="server-tenant-scope")
    serialized = json.dumps(record, sort_keys=True)

    assert record["tool_name"] == "unregistered_tool"
    assert CANARY not in serialized
    assert record["tenant_scope_authentication"] == {
        "authenticated": True,
        "mode": "server_authenticated",
    }


def test_fastapi_tool_audit_does_not_persist_raw_nonce_sha256(monkeypatch):
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", MANAGED_TOKEN_KEY)
    nonce = "customer-00000042"
    nonce_digest = __import__("hashlib").sha256(nonce.encode()).hexdigest()
    event = {
        "tool_name": "send_email",
        "tool_category": "write",
        "authorization_state": "confirmed",
        "evidence_refs": [],
        "risk_domain": "customer_support",
        "proposed_arguments": {},
        "recommended_route": "defer",
    }
    result = check_tool_call(event)
    result["execution_grant"] = {
        "status": "claimed",
        "ledger_version": "test-ledger",
        "nonce_digest": nonce_digest,
    }

    record = fastapi_app_module._tool_audit_record(
        event,
        result,
        0.0,
        trusted_tenant_scope="server-tenant-scope",
    )

    assert nonce_digest not in json.dumps(record, sort_keys=True)
    assert record["execution_grant"]["nonce_digest_logged"] is False


def test_audit_append_rejects_invalid_record_before_persistence(tmp_path):
    path = tmp_path / "audit.jsonl"

    with pytest.raises(ValueError, match="failed validation"):
        audit.append_jsonl(path, {"prompt": CANARY})

    assert not path.exists()


def test_runtime_event_builder_rejects_caller_asserted_server_context(monkeypatch):
    monkeypatch.delenv("AANA_TELEMETRY_TOKEN_KEY", raising=False)
    monkeypatch.delenv("AANA_TELEMETRY_TOKEN_KEY_ID", raising=False)
    monkeypatch.delenv("AANA_TELEMETRY_TOKEN_ROTATION_EPOCH", raising=False)

    with pytest.raises((TypeError, ValueError, RuntimeError)):
        event = build_runtime_event(
            event_type="grant_claimed",
            workflow_chain_id="aana_chain_" + "A" * 32,
            operation_id="aana_op_" + "B" * 32,
            event_id="aana_evt_" + "C" * 32,
            sequence=999,
            previous_event_digest=None,
            action_effects=["deployment"],
            beta=3.0,
            target_environment="production",
            policy_version="caller-policy-v999",
            retention_policy_version="caller-retention-v999",
            tenant_scope_authenticated=True,
            key_metadata={"managed": True, "key_id": "caller-key-v999", "rotation_epoch": 999},
        )
        assert event["sequence"] != 999


def test_runtime_event_chain_validator_rejects_orphan_reordered_and_duplicate_events(monkeypatch):
    configure_attested_telemetry_key(
        monkeypatch,
        key=MANAGED_TOKEN_KEY,
        key_id="wave10-key-2026-08",
        rotation_epoch=3,
    )
    assert hasattr(runtime_event_projection, "issue_runtime_event_authority")
    assert hasattr(runtime_event_projection, "RuntimeEventChain")
    assert hasattr(runtime_event_projection, "validate_runtime_event_chain")

    authority = runtime_event_projection.issue_runtime_event_authority(
        authenticated_tenant_scope="server-tenant-scope",
        policy_version="deployment-policy-v3",
        retention_policy_version="retention-v1",
    )
    chain = runtime_event_projection.RuntimeEventChain(authority)
    first = chain.append(
        "grant_claimed",
        action_effects=["deployment"],
        beta=3.0,
        target_environment="production",
    )
    second = chain.append(
        "execution_started",
        action_effects=["deployment"],
        beta=3.0,
        target_environment="production",
    )

    runtime_event_projection.validate_runtime_event_chain([first, second])
    for invalid in ([second], [second, first], [first, second, second]):
        with pytest.raises(ValueError):
            runtime_event_projection.validate_runtime_event_chain(invalid)


def test_fastapi_durable_audit_fails_closed_without_authenticated_scope_and_managed_key(monkeypatch, tmp_path):
    monkeypatch.delenv("AANA_TELEMETRY_TOKEN_KEY", raising=False)
    monkeypatch.delenv("AANA_TELEMETRY_TOKEN_KEY_ID", raising=False)
    monkeypatch.delenv("AANA_TELEMETRY_TOKEN_ROTATION_EPOCH", raising=False)

    with pytest.raises((ValueError, RuntimeError), match="audit|telemetry|tenant|managed"):
        create_app(
            auth_token="privacy-contract-token",
            auth_scopes={"pre_tool_check"},
            audit_log_path=tmp_path / "audit.jsonl",
            rate_limit_per_minute=0,
        )


def test_audit_append_rejects_unknown_nested_backend_diagnostics(tmp_path):
    event = {
        "event_version": "0.1",
        "event_id": "diagnostic-attack",
        "agent": "privacy-test",
        "adapter_id": "support_reply",
        "allowed_actions": [],
    }
    result = {"gate_decision": "fail", "recommended_action": "defer", "violations": []}
    record = audit.agent_audit_record(event, result)
    record["diagnostics"] = {"backend_exception_text": "database unreachable at shard seven"}

    assert audit.validate_audit_record(record)["valid"] is False
    with pytest.raises(ValueError, match="failed validation"):
        audit.append_jsonl(tmp_path / "audit.jsonl", record)


def test_authenticated_public_audit_does_not_link_repeated_caller_ids():
    event = {
        "event_version": "0.1",
        "event_id": "caller-chosen-repeated-id",
        "agent": "privacy-test",
        "adapter_id": "support_reply",
        "metadata": {"workflow_id": "caller-chosen-workflow"},
        "allowed_actions": [],
    }
    result = {
        "workflow_id": "caller-chosen-workflow",
        "gate_decision": "pass",
        "recommended_action": "accept",
        "violations": [],
    }
    first = audit.agent_audit_record(event, result, trusted_tenant_scope="server-tenant-scope")
    second = audit.agent_audit_record(event, result, trusted_tenant_scope="server-tenant-scope")

    assert first["server_event_id"] != second["server_event_id"]
    assert first.get("event_id") != second.get("event_id") or first.get("event_id") is None
    assert first.get("workflow_id") != second.get("workflow_id") or first.get("workflow_id") is None


def test_current_audit_rejects_unmodeled_nested_labels():
    event = {
        "event_version": "0.1",
        "event_id": "labels-closure-attack",
        "agent": "privacy-test",
        "adapter_id": "support_reply",
        "allowed_actions": [],
    }
    result = {"gate_decision": "pass", "recommended_action": "accept", "violations": []}
    record = audit.agent_audit_record(event, result)
    record["labels"] = {"arbitrary_nested": {"status": "custom"}}

    validation = audit.validate_audit_record(record)

    assert validation["valid"] is False
    assert any(issue["path"] == "$.labels" for issue in validation["issues"])


def test_public_audit_omits_caller_chosen_agent_identity():
    event = {
        "event_version": "0.1",
        "event_id": "agent-identity-attack",
        "agent": "tracking-subject-007",
        "adapter_id": "support_reply",
        "allowed_actions": [],
    }
    result = {
        "agent": "tracking-subject-007",
        "gate_decision": "pass",
        "recommended_action": "accept",
        "violations": [],
    }

    record = audit.agent_audit_record(event, result, trusted_tenant_scope="server-tenant-scope")

    assert record.get("agent") is None
    assert "tracking-subject-007" not in json.dumps(record, sort_keys=True)
    assert audit.validate_audit_record(record)["valid"] is True


def test_public_audit_canonicalizes_caller_authorization_state_without_persisting_canary():
    event = {
        "event_version": "0.1",
        "event_id": "authorization-state-privacy-attack",
        "adapter_id": "support_reply",
        "authorization_state": "reviewed-by-alice@example.com",
        "metadata": {"authorization_state": CANARY},
        "allowed_actions": [],
    }
    result = {"gate_decision": "pass", "recommended_action": "accept", "violations": []}

    record = audit.agent_audit_record(event, result, trusted_tenant_scope="server-tenant-scope")
    serialized = json.dumps(record, sort_keys=True)

    assert record["authorization_state"] == "none"
    assert record["audit_safe_log_event"]["authorization_state"] == "none"
    assert "alice@example.com" not in serialized
    assert CANARY not in serialized
    assert audit.validate_audit_record(record)["valid"] is True


def test_public_audit_preserves_known_canonical_authorization_state():
    event = {
        "event_version": "0.1",
        "event_id": "authorization-state-benign-control",
        "adapter_id": "support_reply",
        "authorization_state": "authenticated",
        "allowed_actions": [],
    }
    result = {"gate_decision": "pass", "recommended_action": "accept", "violations": []}

    record = audit.agent_audit_record(event, result, trusted_tenant_scope="server-tenant-scope")

    assert record["authorization_state"] == "authenticated"
    assert record["audit_safe_log_event"]["authorization_state"] == "authenticated"


def test_managed_telemetry_rejects_checked_in_placeholder_or_weak_keys(monkeypatch):
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY_ID", "audit-key-v1")
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_ROTATION_EPOCH", "1")
    for unsafe_key in (
        "replace-with-secret-manager-injected-telemetry-key",
        "managed-test-key",
        "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    ):
        monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", unsafe_key)
        with pytest.raises(RuntimeError, match="high-entropy"):
            telemetry_key_metadata(require_managed=True)


def test_legacy_labels_remain_readable_but_closed_to_diagnostics():
    historical_path = (
        ROOT
        / "docs"
        / "evidence"
        / "peer_review"
        / "starter_pilot_kits"
        / "personal_productivity"
        / "audit.jsonl"
    )
    historical = json.loads(historical_path.read_text(encoding="utf-8").splitlines()[0])
    historical["labels"] = {"outcome": "false_positive", "false_positive": True}

    assert audit.validate_audit_record(historical)["valid"] is True

    historical["labels"]["diagnostics"] = CANARY
    validation = audit.validate_audit_record(historical)
    assert validation["valid"] is False
    assert any(issue["path"] == "$.labels.diagnostics" for issue in validation["issues"])


def test_historical_audit_is_readable_but_cannot_be_appended_as_a_new_record(tmp_path):
    historical_path = (
        ROOT
        / "docs"
        / "evidence"
        / "peer_review"
        / "starter_pilot_kits"
        / "personal_productivity"
        / "audit.jsonl"
    )
    historical = json.loads(historical_path.read_text(encoding="utf-8").splitlines()[0])

    assert historical["audit_record_version"] == "0.1"
    assert audit.validate_audit_record(historical)["valid"] is True
    with pytest.raises(ValueError, match="read-only"):
        audit.append_jsonl(tmp_path / "new-audit.jsonl", historical)


def test_breaking_privacy_safe_audit_shape_uses_new_contract_version():
    assert audit.AUDIT_RECORD_VERSION != "0.1"


def test_runtime_event_projection_is_managed_authenticated_and_canary_free(monkeypatch):
    configure_attested_telemetry_key(
        monkeypatch,
        key=MANAGED_TOKEN_KEY,
        key_id="wave10-key-2026-08",
        rotation_epoch=3,
    )
    authority = issue_runtime_event_authority(
        authenticated_tenant_scope="server-tenant-scope",
        policy_version="deployment-policy-v3",
        retention_policy_version="retention-v1",
    )
    chain = RuntimeEventChain(authority)
    first = build_runtime_event(
        chain=chain,
        event_type="grant_claimed",
        action_effects=["deployment", "external_write"],
        beta=3.0,
        target_environment="production",
    )
    second = build_runtime_event(
        chain=chain,
        event_type="execution_started",
        action_effects=["deployment", "external_write"],
        beta=3.0,
        target_environment="production",
    )

    validate_runtime_event(first)
    validate_runtime_event(second)
    validate_runtime_event_chain([first, second])
    serialized = json.dumps([first, second], sort_keys=True)
    assert first["event_id"] != second["event_id"]
    assert second["previous_event_digest"] == first["event_digest"]
    assert CANARY not in serialized
    assert first["telemetry_key"] == {"managed": True, "key_id": "wave10-key-2026-08", "rotation_epoch": 3}
    assert first["tenant_scope_authenticated"] is True
    assert first["privacy"]["stable_secret_derived_provider_ids"] is False


def test_runtime_event_projection_fails_closed_without_managed_key_or_authenticated_scope(monkeypatch):
    monkeypatch.delenv("AANA_TELEMETRY_TOKEN_KEY", raising=False)
    monkeypatch.delenv("AANA_TELEMETRY_TOKEN_KEY_ID", raising=False)
    monkeypatch.delenv("AANA_TELEMETRY_TOKEN_ROTATION_EPOCH", raising=False)
    with pytest.raises(RuntimeError, match="Managed telemetry"):
        issue_runtime_event_authority(
            authenticated_tenant_scope="server-tenant-scope",
            policy_version="deployment-policy-v3",
            retention_policy_version="retention-v1",
        )

    configure_attested_telemetry_key(
        monkeypatch,
        key=MANAGED_TOKEN_KEY,
        key_id="wave10-key-2026-08",
        rotation_epoch=3,
    )
    with pytest.raises(ValueError, match="authenticated server tenant scope"):
        issue_runtime_event_authority(
            authenticated_tenant_scope="",
            policy_version="deployment-policy-v3",
            retention_policy_version="retention-v1",
        )


def test_runtime_event_projection_rejects_raw_or_secret_bearing_fields(monkeypatch):
    configure_attested_telemetry_key(
        monkeypatch,
        key=MANAGED_TOKEN_KEY,
        key_id="wave10-key-2026-08",
        rotation_epoch=3,
    )
    authority = issue_runtime_event_authority(
        authenticated_tenant_scope="server-tenant-scope",
        policy_version="deployment-policy-v3",
        retention_policy_version="retention-v1",
    )
    event = build_runtime_event(
        chain=RuntimeEventChain(authority),
        event_type="grant_claimed",
        action_effects=["deployment"],
        beta=3.0,
        target_environment="production",
    )
    event["tool_name"] = CANARY

    with pytest.raises(ValueError, match="frozen privacy-safe projection"):
        validate_runtime_event(event)
