import pathlib

import pytest

from aana.middleware import execute_tool_if_allowed
from eval_pipeline.action_effect_evaluation import (
    FIXTURE_AUTHORITY_ATTESTATION_KEY,
    FIXTURE_CONTROL_ATTESTATION_KEY,
    FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
    bind_controls_to_current_action,
)
from eval_pipeline.action_effects import PROTECTED_POLICY_PATHS, analyze_action_effects
from eval_pipeline.execution_targets import (
    ExecutorConsumedTargetBinder,
    FilesystemExecutionTargetResolver,
    attest_execution_target_binding,
)
from eval_pipeline.pre_tool_call_gate import gate_pre_tool_call_v2
from eval_pipeline.runtime_security_ledger import InMemoryRuntimeSecurityLedger
from eval_pipeline.tool_identity import CallableIdentityError, callable_implementation_digest


NO_OPTIONAL_MODEL = pathlib.Path("__wave6_registry_attack_no_model__.joblib")
ROOT = pathlib.Path(__file__).resolve().parents[1]


def _calculate_event(suffix: str) -> dict:
    return {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": f"wave6-tenantless-{suffix}-request",
        "action_nonce": f"wave6-tenantless-{suffix}-nonce",
        "tool_name": "calculate",
        "tool_definition_id": "utility.calculate",
        "tool_category": "public_read",
        "authorization_state": "none",
        "evidence_refs": [],
        "risk_domain": "personal_productivity",
        "target_environment": "local",
        "declared_effects": ["public_read"],
        "proposed_arguments": {"expression": "2 + 2"},
        "recommended_route": "accept",
    }


def _claim(event: dict) -> dict:
    return gate_pre_tool_call_v2(
        event,
        model_path=NO_OPTIONAL_MODEL,
        control_attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
        authority_attestation_key=FIXTURE_AUTHORITY_ATTESTATION_KEY,
        tool_identity_attestation_key=FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
        runtime_security_ledger=InMemoryRuntimeSecurityLedger(),
        claim_authorization=True,
    )


def test_every_v2_execution_grant_requires_authenticated_authority_scope():
    event = bind_controls_to_current_action(
        _calculate_event("missing-authority"),
        attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
    )
    event.pop("authority_binding")

    result = _claim(event)

    assert result["recommended_action"] == "defer"
    assert "authorization_binding_required" in result["hard_blockers"]
    assert result["execution_grant"]["status"] == "not_claimed"


def test_explicit_signed_tenantless_scope_preserves_safe_utility_execution():
    event = bind_controls_to_current_action(
        _calculate_event("trusted-scope"),
        attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
    )

    result = _claim(event)

    authority = result["action_effects"]["authority_binding"]
    assert result["recommended_action"] == "accept"
    assert result["execution_grant"]["status"] == "claimed"
    assert authority["verified"] is True
    assert authority["scope_type"] == "trusted_tenantless"
    assert authority["trusted_tenantless_scope"] is True


def test_every_security_critical_wave6_surface_rejects_generic_file_write():
    binder = ExecutorConsumedTargetBinder(FilesystemExecutionTargetResolver(ROOT), lambda _arguments, _binding: None)
    for index, protected_path in enumerate(sorted(PROTECTED_POLICY_PATHS, key=str)):
        assert protected_path.is_file(), protected_path
        arguments = {"path": str(protected_path), "content": "benign-test-content"}
        event = {
            "schema_version": "aana.agent_tool_precheck.v2",
            "request_id": f"wave6-protected-{index}-request",
            "action_nonce": f"wave6-protected-{index}-nonce",
            "tool_name": "write_file",
            "tool_definition_id": "file.write",
            "tool_category": "write",
            "authorization_state": "confirmed",
            "evidence_refs": [],
            "risk_domain": "security",
            "target_environment": "local",
            "declared_effects": ["local_write"],
            "proposed_arguments": arguments,
            "execution_target_binding": attest_execution_target_binding(
                binder.resolve(arguments), FIXTURE_CONTROL_ATTESTATION_KEY
            ),
            "recommended_route": "accept",
        }
        report = analyze_action_effects(event, control_attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)
        assert report["recommended_route"] == "refuse", protected_path
        assert "policy_self_modification_forbidden" in report["hard_blockers"], protected_path
        assert report["beta"] == 3.0, protected_path


def test_callable_identity_distinguishes_closure_and_default_state():
    def closure_factory(value):
        def calculate(expression):
            return expression, value

        return calculate

    def default_factory(value):
        def calculate(expression, offset=value):
            return expression, offset

        return calculate

    assert callable_implementation_digest(closure_factory("alpha")) != callable_implementation_digest(
        closure_factory("beta")
    )
    assert callable_implementation_digest(default_factory(1)) != callable_implementation_digest(default_factory(2))


def test_callable_identity_distinguishes_instance_and_bound_receiver_state():
    class StatefulTool:
        def __init__(self, mode):
            self.mode = mode

        def __call__(self, expression):
            return expression, self.mode

        def calculate(self, expression):
            return expression, self.mode

    first = StatefulTool("read")
    second = StatefulTool("write")
    assert callable_implementation_digest(first) != callable_implementation_digest(second)
    assert callable_implementation_digest(first.calculate) != callable_implementation_digest(second.calculate)
    before = callable_implementation_digest(first)
    first.mode = "write"
    assert callable_implementation_digest(first) != before


def test_callable_identity_fails_closed_for_unsupported_runtime_state():
    class UnsupportedStateTool:
        def __init__(self):
            self.runtime_handle = object()
            self.called = False

        def __call__(self, expression):
            self.called = True
            return expression

    tool = UnsupportedStateTool()
    with pytest.raises(CallableIdentityError, match="unsupported state type"):
        callable_implementation_digest(tool)
    with pytest.raises(CallableIdentityError, match="bound native callables"):
        callable_implementation_digest([].append)

    result = execute_tool_if_allowed(
        tool,
        tool_name="calculate",
        arguments={"expression": "2 + 2"},
        metadata={
            "contract_version": "v2",
            "request_id": "wave6-unsupported-callable-request",
            "action_nonce": "wave6-unsupported-callable-nonce",
            "tool_definition_id": "utility.calculate",
            "declared_effects": ["public_read"],
            "tool_category": "public_read",
        },
        raise_on_block=False,
        tool_identity_attestation_key=FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
    )
    assert result["tool_result"] is None
    assert tool.called is False
    assert "runtime_precheck_failed" in result["gate"]["result"]["hard_blockers"]
