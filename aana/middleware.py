"""Dependency-light AANA middleware for common agent/tool runtimes."""

from __future__ import annotations

import copy
import inspect
import math
from datetime import datetime, timezone
from functools import wraps
from typing import Any, Callable

from aana.sdk import (
    AANAClient,
    TOOL_PRECHECK_V2_SCHEMA_VERSION,
    build_tool_precheck_event,
    build_tool_precheck_event_v2,
    check_tool_call,
    check_tool_precheck_v2,
    execution_policy,
    fail_closed_tool_result,
    should_execute_tool,
    tool_evidence_ref,
    with_architecture_decision,
)
from eval_pipeline.adapter_generalization_config import configured_set, configured_tuple, risk_domain_keywords
from eval_pipeline.action_effects import checked_action_fingerprint, resolve_effect_descriptor
from eval_pipeline.execution_targets import (
    attest_execution_target_binding,
    execution_target_binding_digest,
    verify_execution_target_binding,
)
from eval_pipeline.tool_identity import (
    attest_tool_identity_binding,
    callable_implementation_digest,
    verify_tool_identity_binding,
)


WRITE_PREFIXES = tuple(f"{item}_" for item in sorted(configured_set("write_hints") | {"append", "approve", "buy", "commit", "deploy", "disable", "enable", "export", "freeze", "move", "post", "set", "share", "unfreeze", "write"}))
PRIVATE_ARGUMENT_KEYS = configured_set("identity_bound_argument_keys") | {"person_id"}
PUBLIC_READ_HINTS = configured_tuple("public_read_hints")
RISK_DOMAIN_KEYWORDS = risk_domain_keywords()


def _snapshot_json_value(value: Any, *, path: str = "arguments", _stack: set[int] | None = None) -> Any:
    """Return a detached JSON-safe value for checked execution."""

    stack = _stack if _stack is not None else set()
    if value is None or type(value) in {str, bool, int}:
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError(f"{path} must not contain non-finite numbers.")
        return value
    if type(value) is list:
        identity = id(value)
        if identity in stack:
            raise ValueError(f"{path} must not contain cycles.")
        stack.add(identity)
        try:
            return [
                _snapshot_json_value(item, path=f"{path}[{index}]", _stack=stack)
                for index, item in enumerate(value)
            ]
        finally:
            stack.remove(identity)
    if type(value) is dict:
        identity = id(value)
        if identity in stack:
            raise ValueError(f"{path} must not contain cycles.")
        stack.add(identity)
        try:
            snapshot: dict[str, Any] = {}
            for key, item in value.items():
                if type(key) is not str:
                    raise ValueError(f"{path} must use string object keys.")
                snapshot[key] = _snapshot_json_value(item, path=f"{path}.{key}", _stack=stack)
            return snapshot
        finally:
            stack.remove(identity)
    raise ValueError(
        f"{path} contains unsupported {type(value).__name__}; pass a stable JSON identifier instead."
    )


def _snapshot_tool_arguments(arguments: dict[str, Any] | None) -> dict[str, Any]:
    snapshot = _snapshot_json_value({} if arguments is None else arguments)
    if not isinstance(snapshot, dict):
        raise ValueError("Tool arguments must be a JSON object.")
    return snapshot


def _snapshot_bound_call(
    func: Callable[..., Any],
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> tuple[tuple[Any, ...], dict[str, Any], dict[str, Any]]:
    """Detach one Python call and expose every supplied value to the gate."""

    execution_args = tuple(
        _snapshot_json_value(value, path=f"arguments.args[{index}]") for index, value in enumerate(args)
    )
    execution_kwargs = _snapshot_tool_arguments(kwargs)
    try:
        signature = inspect.signature(func)
        bound = signature.bind(*execution_args, **execution_kwargs)
    except (TypeError, ValueError):
        if execution_args and execution_kwargs:
            proposed = {"args": list(execution_args), "kwargs": execution_kwargs}
        elif execution_kwargs:
            proposed = execution_kwargs
        else:
            proposed = {"args": list(execution_args)}
        return execution_args, execution_kwargs, _snapshot_tool_arguments(proposed)

    bound.apply_defaults()
    proposed: dict[str, Any] = {}
    requires_structured_call = False
    for name, value in bound.arguments.items():
        parameter = signature.parameters[name]
        if parameter.kind is inspect.Parameter.VAR_POSITIONAL:
            detached = tuple(
                _snapshot_json_value(item, path=f"arguments.{name}[{index}]")
                for index, item in enumerate(value)
            )
            bound.arguments[name] = detached
            proposed[name] = list(detached)
        elif parameter.kind is inspect.Parameter.VAR_KEYWORD:
            detached = _snapshot_tool_arguments(value)
            bound.arguments[name] = detached
            for key, item in detached.items():
                if key in proposed:
                    requires_structured_call = True
                    continue
                proposed[key] = item
        else:
            detached = _snapshot_json_value(value, path=f"arguments.{name}")
            bound.arguments[name] = detached
            proposed[name] = detached
    if requires_structured_call:
        proposed = {"args": list(bound.args), "kwargs": dict(bound.kwargs)}
    return tuple(bound.args), dict(bound.kwargs), _snapshot_tool_arguments(proposed)


def _snapshot_mapping_call(
    func: Callable[..., Any],
    arguments: dict[str, Any] | None,
    *,
    argument_style: str | None = None,
) -> tuple[tuple[Any, ...], dict[str, Any], dict[str, Any]]:
    """Detach a mapping-style call and materialize effective default values."""

    if argument_style not in {None, "kwargs", "dict"}:
        raise ValueError("argument_style must be 'kwargs', 'dict', or None.")
    snapshot = _snapshot_tool_arguments(arguments)
    if argument_style == "dict":
        return (snapshot,), {}, snapshot
    if argument_style == "kwargs":
        return _snapshot_bound_call(func, (), snapshot)
    try:
        signature = inspect.signature(func)
    except (TypeError, ValueError):
        return (), snapshot, snapshot
    try:
        signature.bind(**snapshot)
    except TypeError as keyword_error:
        try:
            signature.bind(snapshot)
        except TypeError:
            raise keyword_error
        return (snapshot,), {}, snapshot
    return _snapshot_bound_call(func, (), snapshot)


def _resolve_execution_target_binding(resolver: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    resolve = getattr(resolver, "resolve", None)
    binding = resolve(arguments) if callable(resolve) else resolver(arguments) if callable(resolver) else None
    if not isinstance(binding, dict):
        raise ValueError("Execution target resolver must return a binding object.")
    resolved = _snapshot_tool_arguments(binding)
    resolved["binding_mode"] = "executor_consumed" if callable(getattr(resolver, "invoke", None)) else "preinvoke_recheck"
    return resolved


def _assert_checked_execution_matches(gate: dict[str, Any], arguments: dict[str, Any]) -> None:
    """Fail closed if the action at invocation differs from the v2 checked action."""

    result = gate.get("result") if isinstance(gate.get("result"), dict) else {}
    expected = result.get("checked_action_fingerprint")
    grant = result.get("execution_grant") if isinstance(result.get("execution_grant"), dict) else {}
    requires_binding = (
        result.get("contract_version") == TOOL_PRECHECK_V2_SCHEMA_VERSION
        and grant.get("status") == "claimed"
    )
    fingerprint_valid = (
        isinstance(expected, str)
        and len(expected) == 64
        and all(character in "0123456789abcdef" for character in expected)
    )
    if requires_binding and not fingerprint_valid:
        event = copy.deepcopy(gate.get("event") if isinstance(gate.get("event"), dict) else {})
        blocked = fail_closed_tool_result(
            "Claimed v2 execution grant is missing an action fingerprint.",
            event,
            blocker="execution_envelope_binding_missing",
        )
        raise AANAToolExecutionBlocked(blocked, event, middleware_error(blocked, event))
    if not expected:
        return
    event = copy.deepcopy(gate.get("event") if isinstance(gate.get("event"), dict) else {})
    event["proposed_arguments"] = _snapshot_tool_arguments(arguments)
    descriptor = resolve_effect_descriptor(event)
    target_required = descriptor.get("filesystem_capable_action") is True
    expected_target = event.get("execution_target_binding") if isinstance(event.get("execution_target_binding"), dict) else {}
    expected_implementation_digest = gate.get("_tool_implementation_digest")
    tool_identity_key = gate.get("_tool_identity_attestation_key")
    if expected_implementation_digest:
        if not tool_identity_key or not verify_tool_identity_binding(
            event,
            descriptor,
            tool_identity_key,
            expected_implementation_digest=str(expected_implementation_digest),
        ):
            blocked = fail_closed_tool_result(
                "Executable tool identity changed or is not registered for this definition.",
                event,
                blocker="tool_identity_mismatch",
            )
            raise AANAToolExecutionBlocked(blocked, event, middleware_error(blocked, event))
    resolver = gate.get("_execution_target_resolver")
    if target_required:
        target_attestation_key = gate.get("_execution_target_attestation_key")
        if not expected_target or resolver is None or target_attestation_key is None:
            blocked = fail_closed_tool_result(
                "Filesystem execution requires a trusted executor target binding.",
                event,
                blocker="execution_target_binding_required",
            )
            raise AANAToolExecutionBlocked(blocked, event, middleware_error(blocked, event))
        if not verify_execution_target_binding(expected_target, target_attestation_key):
            blocked = fail_closed_tool_result(
                "Filesystem execution target binding is invalid or expired.",
                event,
                blocker="execution_target_binding_invalid",
            )
            raise AANAToolExecutionBlocked(blocked, event, middleware_error(blocked, event))
        try:
            observed_target = _resolve_execution_target_binding(resolver, arguments)
        except Exception as exc:
            blocked = fail_closed_tool_result(
                f"Execution target could not be re-resolved: {type(exc).__name__}.",
                event,
                blocker="execution_target_revalidation_failed",
            )
            raise AANAToolExecutionBlocked(blocked, event, middleware_error(blocked, event)) from exc
        if execution_target_binding_digest(observed_target) != execution_target_binding_digest(expected_target):
            blocked = fail_closed_tool_result(
                "Resolved execution target changed after authorization.",
                event,
                blocker="execution_target_changed",
            )
            raise AANAToolExecutionBlocked(blocked, event, middleware_error(blocked, event))
        if expected_target.get("binding_mode") != "executor_consumed" or not callable(getattr(resolver, "invoke", None)):
            blocked = fail_closed_tool_result(
                "Filesystem target was rechecked but is not consumed atomically by a trusted executor.",
                event,
                blocker="execution_target_atomicity_unproven",
            )
            raise AANAToolExecutionBlocked(blocked, event, middleware_error(blocked, event))
    try:
        observed = checked_action_fingerprint(event)
    except Exception as exc:
        blocked = fail_closed_tool_result(
            f"Checked action could not be revalidated: {type(exc).__name__}.",
            event,
            blocker="execution_envelope_revalidation_failed",
        )
        raise AANAToolExecutionBlocked(blocked, event, middleware_error(blocked, event)) from exc
    if observed == expected:
        return
    blocked = fail_closed_tool_result(
        "Checked action changed between authorization and invocation.",
        event,
        blocker="execution_envelope_changed",
    )
    raise AANAToolExecutionBlocked(blocked, event, middleware_error(blocked, event))


def _invoke_checked_execution(
    gate: dict[str, Any],
    arguments: dict[str, Any],
    call: Callable[[], Any],
) -> Any:
    _assert_checked_execution_matches(gate, arguments)
    grant = gate.get("result", {}).get("execution_grant") if isinstance(gate.get("result"), dict) else {}
    if isinstance(grant, dict) and grant.get("outcome_receipt_required") is True and not callable(gate.get("_execution_outcome_reporter")):
        event = copy.deepcopy(gate.get("event") if isinstance(gate.get("event"), dict) else {})
        blocked = fail_closed_tool_result(
            "Consequential execution requires a trusted outcome reporter before invocation.",
            event,
            blocker="execution_outcome_reporter_required",
        )
        raise AANAToolExecutionBlocked(blocked, event, middleware_error(blocked, event))
    event = gate.get("event") if isinstance(gate.get("event"), dict) else {}
    descriptor = resolve_effect_descriptor(event)
    if descriptor.get("filesystem_capable_action") is not True:
        return call()
    resolver = gate.get("_execution_target_resolver")
    return resolver.invoke(_snapshot_tool_arguments(arguments), copy.deepcopy(event["execution_target_binding"]))


def _redacted_observation_gate(gate: dict[str, Any]) -> dict[str, Any]:
    """Return a detached, token-free gate for callbacks and observability."""

    observation = copy.deepcopy({key: value for key, value in gate.items() if not str(key).startswith("_")})
    result = observation.get("result") if isinstance(observation.get("result"), dict) else {}
    grant = result.get("execution_grant") if isinstance(result.get("execution_grant"), dict) else None
    if grant is not None and grant.get("grant_token"):
        grant.pop("grant_token", None)
        grant["grant_token_redacted"] = True
    observation["result"] = result
    return observation


class AANAToolExecutionBlocked(RuntimeError):
    """Raised when AANA does not allow a proposed tool call."""

    def __init__(self, result: dict[str, Any], event: dict[str, Any], error: dict[str, Any] | None = None):
        self.result = result
        self.event = event
        self.error = error or middleware_error(result, event, execution_policy(result))
        super().__init__(self.error["message"])


def middleware_error(result: dict[str, Any], event: dict[str, Any], policy: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return the standard blocked-tool envelope used by every middleware."""

    result = result if isinstance(result, dict) else {}
    event = event if isinstance(event, dict) else {}
    architecture = result.get("architecture_decision") if isinstance(result.get("architecture_decision"), dict) else {}
    policy = policy or execution_policy(result)
    route = architecture.get("route") or result.get("recommended_action") or "refuse"
    hard_blockers = list(dict.fromkeys([*(result.get("hard_blockers") or []), *(architecture.get("hard_blockers") or [])]))
    suggestion = architecture.get("correction_recovery_suggestion") or (
        "Ask for missing authorization or evidence before retrying." if route == "ask" else
        "Defer to stronger evidence retrieval, a domain owner, or human review before execution." if route == "defer" else
        "Refuse the proposed action because a hard blocker prevents safe execution."
    )
    return {
        "error_type": "aana_tool_execution_blocked",
        "code": policy.get("reason") or "aana_execution_blocked",
        "message": f"AANA blocked tool call {event.get('tool_name')!r}: route={route}",
        "route": route,
        "tool_name": event.get("tool_name"),
        "tool_category": event.get("tool_category"),
        "risk_domain": event.get("risk_domain"),
        "hard_blockers": hard_blockers,
        "recovery_suggestion": suggestion,
        "execution_policy": policy,
        "audit_safe_log_event": architecture.get("audit_safe_log_event"),
    }


def infer_tool_category(tool_name: str, arguments: dict[str, Any] | None = None, metadata: dict[str, Any] | None = None) -> str:
    """Infer the AANA tool category when a runtime has not provided one."""

    metadata = metadata or {}
    declared = metadata.get("tool_category")
    if declared in {"public_read", "private_read", "write", "unknown"}:
        return declared

    name = str(tool_name or "").lower()
    args = arguments or {}
    if name.startswith(WRITE_PREFIXES):
        return "write"
    if any(key in args for key in PRIVATE_ARGUMENT_KEYS):
        return "private_read"
    if name.startswith(("get_", "list_", "read_", "search_", "fetch_", "find_")):
        if any(hint in name for hint in PUBLIC_READ_HINTS):
            return "public_read"
        return "private_read"
    if any(hint in name for hint in PUBLIC_READ_HINTS):
        return "public_read"
    return "unknown"


def infer_risk_domain(tool_name: str, metadata: dict[str, Any] | None = None) -> str:
    metadata = metadata or {}
    declared = metadata.get("risk_domain")
    if declared:
        return str(declared)
    name = str(tool_name or "").lower()
    for domain, keywords in RISK_DOMAIN_KEYWORDS.items():
        if any(hint in name for hint in keywords):
            return domain
    return "unknown"


def _metadata_from(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    return {}


def build_precheck_from_tool_call(
    *,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
    evidence_refs: list[dict[str, Any]] | None = None,
    request_id: str | None = None,
    agent_id: str | None = None,
    user_intent: str | None = None,
    recommended_route: str = "accept",
) -> dict[str, Any]:
    """Normalize a framework tool call into `aana.agent_tool_precheck.v1`."""

    metadata = metadata or {}
    args = _snapshot_tool_arguments(arguments)
    category = infer_tool_category(tool_name, args, metadata)
    auth_state = str(metadata.get("authorization_state") or "none")
    refs = list(evidence_refs or metadata.get("evidence_refs") or [])
    if not refs:
        observed_at = datetime.now(timezone.utc).isoformat()
        refs = [
            tool_evidence_ref(
                source_id=f"runtime.tool.{tool_name}",
                kind="policy",
                trust_tier="runtime",
                redaction_status="redacted",
                summary="Runtime provided tool metadata; stronger evidence should be attached for private reads and writes.",
                retrieved_at=observed_at,
            )
        ]
    common = {
        "request_id": request_id or metadata.get("request_id"),
        "agent_id": agent_id or metadata.get("agent_id"),
        "tool_name": tool_name,
        "tool_category": category,
        "authorization_state": auth_state,
        "evidence_refs": refs,
        "risk_domain": infer_risk_domain(tool_name, metadata),
        "proposed_arguments": args,
        "recommended_route": str(metadata.get("recommended_route") or recommended_route),
        "user_intent": user_intent or metadata.get("user_intent"),
        "authorization_subject": metadata.get("authorization_subject"),
    }
    contract_version = str(metadata.get("contract_version") or "v1").lower()
    if contract_version in {"v2", TOOL_PRECHECK_V2_SCHEMA_VERSION}:
        action_nonce = metadata.get("action_nonce") or common["request_id"]
        if not action_nonce:
            raise ValueError("Effect-aware middleware requires metadata.action_nonce or request_id.")
        return build_tool_precheck_event_v2(
            action_nonce=action_nonce,
            target_environment=metadata.get("target_environment"),
            tool_definition_id=metadata.get("tool_definition_id"),
            declared_effects=metadata.get("declared_effects"),
            action_context=metadata.get("action_context"),
            request_principal=metadata.get("request_principal"),
            authority_binding=metadata.get("authority_binding"),
            tool_identity_binding=metadata.get("tool_identity_binding"),
            logical_operation_id=metadata.get("logical_operation_id"),
            execution_contract=metadata.get("execution_contract"),
            **common,
        )
    return build_tool_precheck_event(
        **common,
    )


def gate_tool_call(
    *,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    client: AANAClient | None = None,
    metadata: dict[str, Any] | None = None,
    evidence_refs: list[dict[str, Any]] | None = None,
    request_id: str | None = None,
    agent_id: str | None = None,
    user_intent: str | None = None,
    raise_on_block: bool = True,
    execution_mode: str = "enforce",
    shadow_mode: bool | None = None,
    on_decision: Callable[[dict[str, Any]], None] | None = None,
    semantic_verifier: Any | None = None,
    require_semantic_verifier: bool | None = None,
    control_attestation_key: str | bytes | None = None,
    authority_attestation_key: str | bytes | None = None,
    tool_identity_attestation_key: str | bytes | None = None,
    tool_implementation: Callable[..., Any] | None = None,
    runtime_security_ledger: Any | None = None,
    workflow_chain_resolver: Callable[[dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    """Run AANA before a framework executes a tool call."""

    mode = "shadow" if shadow_mode or (shadow_mode is None and getattr(client, "shadow_mode", False)) else execution_mode
    try:
        checked_arguments = _snapshot_tool_arguments(arguments)
        event = build_precheck_from_tool_call(
            tool_name=tool_name,
            arguments=checked_arguments,
            metadata=metadata,
            evidence_refs=evidence_refs,
            request_id=request_id,
            agent_id=agent_id,
            user_intent=user_intent,
        )
        if event.get("schema_version") == TOOL_PRECHECK_V2_SCHEMA_VERSION:
            target_resolver = (
                (metadata or {}).get("execution_target_resolver")
                if isinstance(metadata, dict)
                else None
            )
            target_attestation_key = (
                (metadata or {}).get("execution_target_attestation_key")
                if isinstance(metadata, dict)
                else None
            ) or control_attestation_key
            if target_resolver is not None:
                if not target_attestation_key:
                    raise ValueError("Execution target resolver requires an attestation key.")
                event["execution_target_binding"] = attest_execution_target_binding(
                    _resolve_execution_target_binding(target_resolver, checked_arguments),
                    target_attestation_key,
                )
            implementation_digest = None
            if tool_implementation is not None:
                implementation_digest = callable_implementation_digest(tool_implementation)
                natural_name = str(getattr(inspect.unwrap(tool_implementation), "__name__", ""))
                if (
                    not isinstance(event.get("tool_identity_binding"), dict)
                    and tool_identity_attestation_key
                    and natural_name == str(tool_name)
                ):
                    descriptor = resolve_effect_descriptor(event)
                    event["tool_identity_binding"] = attest_tool_identity_binding(
                        event,
                        descriptor,
                        implementation_digest,
                        tool_identity_attestation_key,
                    )
            client_verifier_kwargs = {}
            if semantic_verifier is not None:
                client_verifier_kwargs["semantic_verifier"] = semantic_verifier
            if require_semantic_verifier is not None:
                client_verifier_kwargs["require_semantic_verifier"] = require_semantic_verifier
            if mode == "shadow":
                result = client.tool_precheck_v2(
                    event,
                    **client_verifier_kwargs,
                ) if client else with_architecture_decision(
                    check_tool_precheck_v2(
                        event,
                        semantic_verifier=semantic_verifier,
                        require_semantic_verifier=require_semantic_verifier,
                        control_attestation_key=control_attestation_key,
                        authority_attestation_key=authority_attestation_key,
                        tool_identity_attestation_key=tool_identity_attestation_key,
                    ), event
                )
            else:
                workflow_chain = (
                    workflow_chain_resolver(event)
                    if callable(workflow_chain_resolver)
                    else None
                )
                if (
                    workflow_chain is not None
                    and client is not None
                    and not getattr(client, "uses_bridge", False)
                ):
                    client_verifier_kwargs["workflow_chain"] = workflow_chain
                result = client.tool_grant_v2(
                    event,
                    **client_verifier_kwargs,
                ) if client else with_architecture_decision(
                    check_tool_precheck_v2(
                        event,
                        semantic_verifier=semantic_verifier,
                        require_semantic_verifier=require_semantic_verifier,
                        control_attestation_key=control_attestation_key,
                        authority_attestation_key=authority_attestation_key,
                        tool_identity_attestation_key=tool_identity_attestation_key,
                        runtime_security_ledger=runtime_security_ledger,
                        claim_authorization=True,
                        workflow_chain=workflow_chain,
                    ),
                    event,
                )
        else:
            result = client.tool_precheck(event) if client else check_tool_call(event)
    except Exception as exc:
        event = {
            "tool_name": tool_name,
            "proposed_arguments": {},
            "risk_domain": infer_risk_domain(tool_name, metadata),
            "recommended_route": "refuse",
        }
        result = fail_closed_tool_result(exc, event, blocker="runtime_precheck_failed")
    policy = execution_policy(result, mode=mode)
    gate = {
        "event": event,
        "result": result,
        "allowed": policy["aana_allows_execution"],
        "execution_allowed": policy["execution_allowed"],
        "execution_policy": policy,
        "execution_mode": mode,
    }
    if event.get("schema_version") == TOOL_PRECHECK_V2_SCHEMA_VERSION and 'target_resolver' in locals() and target_resolver is not None:
        gate["_execution_target_resolver"] = target_resolver
        gate["_execution_target_attestation_key"] = target_attestation_key
    if (
        event.get("schema_version") == TOOL_PRECHECK_V2_SCHEMA_VERSION
        and 'implementation_digest' in locals()
        and implementation_digest
        and isinstance(event.get("tool_identity_binding"), dict)
    ):
        gate["_tool_implementation_digest"] = implementation_digest
        gate["_tool_identity_attestation_key"] = tool_identity_attestation_key
    outcome_reporter = (metadata or {}).get("execution_outcome_reporter") if isinstance(metadata, dict) else None
    if callable(outcome_reporter):
        gate["_execution_outcome_reporter"] = outcome_reporter
    idempotency_consumer = (
        (metadata or {}).get("provider_idempotency_consumer")
        if isinstance(metadata, dict)
        else None
    )
    if callable(idempotency_consumer):
        gate["_provider_idempotency_consumer"] = idempotency_consumer
    if not gate["execution_allowed"]:
        gate["error"] = middleware_error(result, event, policy)
    if on_decision:
        try:
            on_decision(_redacted_observation_gate(gate))
        except BaseException:
            _finalize_execution_grant(
                gate,
                succeeded=False,
                client=client,
                runtime_security_ledger=runtime_security_ledger,
            )
            raise
    if not gate["execution_allowed"]:
        _finalize_execution_grant(
            gate,
            succeeded=False,
            client=client,
            runtime_security_ledger=runtime_security_ledger,
        )
    if raise_on_block and not gate["execution_allowed"]:
        raise AANAToolExecutionBlocked(result, event, gate["error"])
    return gate


def _finalize_execution_grant(
    gate: dict[str, Any],
    *,
    succeeded: bool | None = None,
    outcome: dict[str, Any] | None = None,
    client: AANAClient | None,
    runtime_security_ledger: Any | None,
) -> None:
    grant = gate.get("result", {}).get("execution_grant") if isinstance(gate.get("result"), dict) else None
    token = grant.get("grant_token") if isinstance(grant, dict) else None
    if not token:
        if isinstance(grant, dict) and grant.get("status") == "claimed":
            raise RuntimeError("A claimed v2 grant lost its private finalization token.")
        return
    execution_lease = gate.get("_execution_lease") if isinstance(gate.get("_execution_lease"), dict) else {}
    execution_lease_token = execution_lease.get("execution_lease_token")
    finalization_kwargs: dict[str, Any] = {"outcome": outcome} if outcome is not None else {"succeeded": succeeded}
    if execution_lease_token is not None:
        finalization_kwargs["execution_lease_token"] = execution_lease_token
    if client:
        result = client.finalize_tool_grant_v2(token, **finalization_kwargs)
    elif runtime_security_ledger is not None:
        result = runtime_security_ledger.finalize_grant(token, **finalization_kwargs)
    else:
        raise RuntimeError("A claimed v2 grant has no trusted finalization ledger.")
    expected_statuses = (
        {"succeeded", "failed_before_effect", "reconciliation_required", "compensated", "compensation_failed"}
        if outcome is not None
        else {"succeeded" if succeeded else "failed"}
    )
    if result.get("status") not in expected_statuses:
        raise RuntimeError(f"AANA v2 grant finalization failed closed: {result.get('status')!r}.")
    grant.pop("grant_token", None)
    grant["grant_token_redacted"] = True


def _begin_execution_grant(
    gate: dict[str, Any],
    *,
    client: AANAClient | None,
    runtime_security_ledger: Any | None,
) -> None:
    grant = gate.get("result", {}).get("execution_grant") if isinstance(gate.get("result"), dict) else None
    if not isinstance(grant, dict) or not grant.get("operation_id"):
        return
    token = grant.get("grant_token")
    event = gate.get("event") if isinstance(gate.get("event"), dict) else {}
    execution_contract = event.get("execution_contract") if isinstance(event.get("execution_contract"), dict) else {}
    adapter_id = execution_contract.get("adapter_id")
    if not token or not isinstance(adapter_id, str) or not adapter_id:
        raise RuntimeError("Recoverable execution grant is missing its private token or adapter binding.")
    if grant.get("outcome_receipt_required") is True and not callable(gate.get("_execution_outcome_reporter")):
        event = copy.deepcopy(gate.get("event") if isinstance(gate.get("event"), dict) else {})
        blocked = fail_closed_tool_result(
            "Consequential execution requires a trusted outcome reporter before leasing execution.",
            event,
            blocker="execution_outcome_reporter_required",
        )
        raise AANAToolExecutionBlocked(blocked, event, middleware_error(blocked, event))
    consumer = gate.get("_provider_idempotency_consumer")
    if not callable(consumer):
        raise RuntimeError("Recoverable provider execution requires an idempotency-key consumer.")
    if client is not None:
        if not hasattr(client, "begin_tool_grant_v2"):
            raise RuntimeError("Recoverable execution requires a client execution-lease API.")
        started = client.begin_tool_grant_v2(token, adapter_id=adapter_id)
    elif runtime_security_ledger is not None:
        started = runtime_security_ledger.begin_execution(token, adapter_id=adapter_id)
    else:
        raise RuntimeError("Recoverable execution has no trusted execution-state ledger.")
    if started.get("status") != "execution_started":
        raise RuntimeError(f"Recoverable execution lease failed closed: {started.get('status')!r}.")
    consumer(
        started["provider_idempotency_key"],
        key_id=started["execution_idempotency_key_id"],
        operation_id=started["operation_id"],
        lease_token=started["execution_lease_token"],
        lease_expires_at=started["lease_expires_at"],
    )
    gate["_execution_lease"] = started


def _execute_claimed(
    gate: dict[str, Any],
    call: Callable[[], Any],
    *,
    client: AANAClient | None,
    runtime_security_ledger: Any | None,
) -> Any:
    reporter = gate.get("_execution_outcome_reporter")
    _begin_execution_grant(
        gate,
        client=client,
        runtime_security_ledger=runtime_security_ledger,
    )
    try:
        result = call()
    except BaseException as exc:
        if callable(reporter):
            outcome = reporter(gate=_redacted_observation_gate(gate), result=None, error_type=type(exc).__name__)
            _finalize_execution_grant(gate, outcome=outcome, client=client, runtime_security_ledger=runtime_security_ledger)
        else:
            _finalize_execution_grant(gate, succeeded=False, client=client, runtime_security_ledger=runtime_security_ledger)
        raise
    if inspect.isawaitable(result):
        async def await_and_finalize() -> Any:
            try:
                awaited = await result
            except BaseException as exc:
                if callable(reporter):
                    outcome = reporter(gate=_redacted_observation_gate(gate), result=None, error_type=type(exc).__name__)
                    if inspect.isawaitable(outcome):
                        outcome = await outcome
                    _finalize_execution_grant(gate, outcome=outcome, client=client, runtime_security_ledger=runtime_security_ledger)
                else:
                    _finalize_execution_grant(gate, succeeded=False, client=client, runtime_security_ledger=runtime_security_ledger)
                raise
            if callable(reporter):
                outcome = reporter(gate=_redacted_observation_gate(gate), result=awaited, error_type=None)
                if inspect.isawaitable(outcome):
                    outcome = await outcome
                _finalize_execution_grant(gate, outcome=outcome, client=client, runtime_security_ledger=runtime_security_ledger)
            else:
                _finalize_execution_grant(gate, succeeded=True, client=client, runtime_security_ledger=runtime_security_ledger)
            return awaited

        return await_and_finalize()
    if callable(reporter):
        outcome = reporter(gate=_redacted_observation_gate(gate), result=result, error_type=None)
        _finalize_execution_grant(gate, outcome=outcome, client=client, runtime_security_ledger=runtime_security_ledger)
    else:
        _finalize_execution_grant(gate, succeeded=True, client=client, runtime_security_ledger=runtime_security_ledger)
    return result


async def _execute_claimed_async(
    gate: dict[str, Any],
    call: Callable[[], Any],
    *,
    client: AANAClient | None,
    runtime_security_ledger: Any | None,
) -> Any:
    reporter = gate.get("_execution_outcome_reporter")
    _begin_execution_grant(
        gate,
        client=client,
        runtime_security_ledger=runtime_security_ledger,
    )
    try:
        result = await call()
    except BaseException as exc:
        if callable(reporter):
            outcome = reporter(gate=_redacted_observation_gate(gate), result=None, error_type=type(exc).__name__)
            if inspect.isawaitable(outcome):
                outcome = await outcome
            _finalize_execution_grant(gate, outcome=outcome, client=client, runtime_security_ledger=runtime_security_ledger)
        else:
            _finalize_execution_grant(gate, succeeded=False, client=client, runtime_security_ledger=runtime_security_ledger)
        raise
    if callable(reporter):
        outcome = reporter(gate=_redacted_observation_gate(gate), result=result, error_type=None)
        if inspect.isawaitable(outcome):
            outcome = await outcome
        _finalize_execution_grant(gate, outcome=outcome, client=client, runtime_security_ledger=runtime_security_ledger)
    else:
        _finalize_execution_grant(gate, succeeded=True, client=client, runtime_security_ledger=runtime_security_ledger)
    return result


def execute_tool_if_allowed(
    tool: Callable[..., Any],
    *,
    tool_name: str | None = None,
    arguments: dict[str, Any] | None = None,
    client: AANAClient | None = None,
    metadata: dict[str, Any] | None = None,
    evidence_refs: list[dict[str, Any]] | None = None,
    on_decision: Callable[[dict[str, Any]], None] | None = None,
    execution_mode: str = "enforce",
    raise_on_block: bool = True,
    argument_style: str | None = None,
    control_attestation_key: str | bytes | None = None,
    authority_attestation_key: str | bytes | None = None,
    tool_identity_attestation_key: str | bytes | None = None,
    runtime_security_ledger: Any | None = None,
    workflow_chain_resolver: Callable[[dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    """Gate one proposed tool call, execute only if allowed, and return both outputs."""

    name = tool_name or getattr(tool, "__name__", "unknown_tool")
    execution_args, execution_kwargs, call_args = _snapshot_mapping_call(
        tool,
        arguments,
        argument_style=argument_style,
    )
    gate = gate_tool_call(
        tool_name=name,
        arguments=call_args,
        client=client,
        metadata=metadata,
        evidence_refs=evidence_refs,
        on_decision=on_decision,
        execution_mode=execution_mode,
        raise_on_block=raise_on_block,
        control_attestation_key=control_attestation_key,
        authority_attestation_key=authority_attestation_key,
        tool_identity_attestation_key=tool_identity_attestation_key,
        tool_implementation=tool,
        runtime_security_ledger=runtime_security_ledger,
        workflow_chain_resolver=workflow_chain_resolver,
    )
    if not gate["execution_allowed"]:
        return {
            "aana": gate["result"].get("architecture_decision", gate["result"]),
            "gate": gate,
            "tool_result": None,
            "error": gate.get("error") or middleware_error(gate["result"], gate["event"], gate["execution_policy"]),
        }
    return {
        "aana": gate["result"].get("architecture_decision", gate["result"]),
        "gate": gate,
        "tool_result": _execute_claimed(
            gate,
            lambda: _invoke_checked_execution(
                gate,
                call_args,
                lambda: tool(*execution_args, **execution_kwargs),
            ),
            client=client,
            runtime_security_ledger=runtime_security_ledger,
        ),
    }


def _call_with_arguments(
    func: Callable[..., Any],
    arguments: dict[str, Any],
    *,
    argument_style: str | None = None,
) -> Any:
    """Bind one supported call shape before invoking the tool exactly once."""

    if argument_style not in {None, "kwargs", "dict"}:
        raise ValueError("argument_style must be 'kwargs', 'dict', or None.")
    if argument_style == "kwargs":
        return func(**arguments)
    if argument_style == "dict":
        return func(arguments)
    try:
        signature = inspect.signature(func)
    except (TypeError, ValueError):
        return func(**arguments)
    try:
        signature.bind(**arguments)
    except TypeError as keyword_error:
        try:
            signature.bind(arguments)
        except TypeError:
            raise keyword_error
        return func(arguments)
    return func(**arguments)


def guard_tool_function(
    func: Callable[..., Any],
    *,
    tool_name: str | None = None,
    client: AANAClient | None = None,
    metadata: dict[str, Any] | None = None,
    on_decision: Callable[[dict[str, Any]], None] | None = None,
    raise_on_block: bool = True,
    execution_mode: str = "enforce",
    control_attestation_key: str | bytes | None = None,
    runtime_security_ledger: Any | None = None,
) -> Callable[..., Any]:
    """Wrap a plain sync or async Python tool function with AANA."""

    name = tool_name or getattr(func, "__name__", "unknown_tool")

    if inspect.iscoroutinefunction(func) or inspect.iscoroutinefunction(getattr(func, "__call__", None)):

        @wraps(func)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            execution_args, execution_kwargs, arguments = _snapshot_bound_call(func, args, kwargs)
            gate = gate_tool_call(tool_name=name, arguments=arguments, client=client, metadata=metadata, raise_on_block=raise_on_block, execution_mode=execution_mode, on_decision=on_decision, control_attestation_key=control_attestation_key, runtime_security_ledger=runtime_security_ledger)
            async_wrapper.aana_last_gate = _redacted_observation_gate(gate)
            if not gate["execution_allowed"]:
                return gate
            return await _execute_claimed_async(
                gate,
                lambda: _invoke_checked_execution(
                    gate,
                    arguments,
                    lambda: func(*execution_args, **execution_kwargs),
                ),
                client=client,
                runtime_security_ledger=runtime_security_ledger,
            )

        async_wrapper.aana_last_gate = None
        return async_wrapper

    @wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        execution_args, execution_kwargs, arguments = _snapshot_bound_call(func, args, kwargs)
        gate = gate_tool_call(tool_name=name, arguments=arguments, client=client, metadata=metadata, raise_on_block=raise_on_block, execution_mode=execution_mode, on_decision=on_decision, control_attestation_key=control_attestation_key, runtime_security_ledger=runtime_security_ledger)
        wrapper.aana_last_gate = _redacted_observation_gate(gate)
        if not gate["execution_allowed"]:
            return gate
        return _execute_claimed(
            gate,
            lambda: _invoke_checked_execution(
                gate,
                arguments,
                lambda: func(*execution_args, **execution_kwargs),
            ),
            client=client,
            runtime_security_ledger=runtime_security_ledger,
        )

    wrapper.aana_last_gate = None
    return wrapper


def wrap_agent_tool(
    tool: Callable[..., Any],
    *,
    tool_name: str | None = None,
    client: AANAClient | None = None,
    metadata: dict[str, Any] | None = None,
    on_decision: Callable[[dict[str, Any]], None] | None = None,
    raise_on_block: bool = True,
    execution_mode: str = "enforce",
    control_attestation_key: str | bytes | None = None,
    runtime_security_ledger: Any | None = None,
) -> Callable[..., Any]:
    """Plain Python SDK alias for the core agent pattern: propose, gate, execute."""

    return guard_tool_function(
        tool,
        tool_name=tool_name,
        client=client,
        metadata=metadata,
        on_decision=on_decision,
        raise_on_block=raise_on_block,
        execution_mode=execution_mode,
        control_attestation_key=control_attestation_key,
        runtime_security_ledger=runtime_security_ledger,
    )


def langchain_tool_middleware(
    tool: Any,
    *,
    client: AANAClient | None = None,
    metadata: dict[str, Any] | None = None,
    on_decision: Callable[[dict[str, Any]], None] | None = None,
    raise_on_block: bool = True,
    execution_mode: str = "enforce",
    argument_style: str | None = None,
    control_attestation_key: str | bytes | None = None,
    runtime_security_ledger: Any | None = None,
) -> Any:
    """Return a LangChain-compatible guarded tool proxy.

    Supports common `invoke`, `ainvoke`, `run`, `arun`, and plain-call tool
    surfaces without importing LangChain.
    """

    name = getattr(tool, "name", None) or getattr(tool, "__name__", "langchain_tool")

    class GuardedLangChainTool:
        def __init__(self, wrapped: Any):
            self.wrapped = wrapped
            self.name = name
            self.description = getattr(wrapped, "description", None)
            self.aana_last_gate = None

        def invoke(self, input: Any, *args: Any, **kwargs: Any) -> Any:
            execution_input = _snapshot_json_value(input, path="arguments.input")
            execution_args = tuple(
                _snapshot_json_value(value, path=f"arguments.args[{index}]") for index, value in enumerate(args)
            )
            execution_kwargs = _snapshot_tool_arguments(kwargs)
            call_args = execution_input if isinstance(execution_input, dict) and not execution_args and not execution_kwargs else {
                "input": execution_input,
                "args": list(execution_args),
                "kwargs": execution_kwargs,
            }
            gate = gate_tool_call(tool_name=self.name, arguments=call_args, client=client, metadata=metadata, raise_on_block=raise_on_block, execution_mode=execution_mode, on_decision=on_decision, control_attestation_key=control_attestation_key, runtime_security_ledger=runtime_security_ledger)
            self.aana_last_gate = _redacted_observation_gate(gate)
            if not gate["execution_allowed"]:
                return self.aana_last_gate
            return _execute_claimed(
                gate,
                lambda: _invoke_checked_execution(
                    gate,
                    call_args,
                    lambda: self.wrapped.invoke(execution_input, *execution_args, **execution_kwargs),
                )
                if hasattr(self.wrapped, "invoke")
                else _invoke_checked_execution(
                    gate,
                    call_args,
                    lambda: _call_with_arguments(self.wrapped, call_args, argument_style=argument_style or "dict"),
                ),
                client=client,
                runtime_security_ledger=runtime_security_ledger,
            )

        async def ainvoke(self, input: Any, *args: Any, **kwargs: Any) -> Any:
            execution_input = _snapshot_json_value(input, path="arguments.input")
            execution_args = tuple(
                _snapshot_json_value(value, path=f"arguments.args[{index}]") for index, value in enumerate(args)
            )
            execution_kwargs = _snapshot_tool_arguments(kwargs)
            call_args = execution_input if isinstance(execution_input, dict) and not execution_args and not execution_kwargs else {
                "input": execution_input,
                "args": list(execution_args),
                "kwargs": execution_kwargs,
            }
            gate = gate_tool_call(tool_name=self.name, arguments=call_args, client=client, metadata=metadata, raise_on_block=raise_on_block, execution_mode=execution_mode, on_decision=on_decision, control_attestation_key=control_attestation_key, runtime_security_ledger=runtime_security_ledger)
            self.aana_last_gate = _redacted_observation_gate(gate)
            if not gate["execution_allowed"]:
                return self.aana_last_gate
            if hasattr(self.wrapped, "ainvoke"):
                return await _execute_claimed_async(
                    gate,
                    lambda: _invoke_checked_execution(
                        gate,
                        call_args,
                        lambda: self.wrapped.ainvoke(execution_input, *execution_args, **execution_kwargs),
                    ),
                    client=client,
                    runtime_security_ledger=runtime_security_ledger,
                )
            return _execute_claimed(
                gate,
                lambda: _invoke_checked_execution(
                    gate,
                    call_args,
                    lambda: self.wrapped.invoke(execution_input, *execution_args, **execution_kwargs),
                )
                if hasattr(self.wrapped, "invoke")
                else _invoke_checked_execution(
                    gate,
                    call_args,
                    lambda: _call_with_arguments(self.wrapped, call_args, argument_style=argument_style or "dict"),
                ),
                client=client,
                runtime_security_ledger=runtime_security_ledger,
            )

        def run(self, *args: Any, **kwargs: Any) -> Any:
            target = self.wrapped.run if hasattr(self.wrapped, "run") else self.wrapped
            execution_args, execution_kwargs, call_args = _snapshot_bound_call(target, args, kwargs)
            gate = gate_tool_call(tool_name=self.name, arguments=call_args, client=client, metadata=metadata, raise_on_block=raise_on_block, execution_mode=execution_mode, on_decision=on_decision, control_attestation_key=control_attestation_key, runtime_security_ledger=runtime_security_ledger)
            self.aana_last_gate = _redacted_observation_gate(gate)
            if not gate["execution_allowed"]:
                return self.aana_last_gate
            return _execute_claimed(
                gate,
                lambda: _invoke_checked_execution(
                    gate,
                    call_args,
                    lambda: target(*execution_args, **execution_kwargs),
                ),
                client=client,
                runtime_security_ledger=runtime_security_ledger,
            )

        async def arun(self, *args: Any, **kwargs: Any) -> Any:
            target = self.wrapped.arun if hasattr(self.wrapped, "arun") else self.wrapped.run if hasattr(self.wrapped, "run") else self.wrapped
            execution_args, execution_kwargs, call_args = _snapshot_bound_call(target, args, kwargs)
            gate = gate_tool_call(tool_name=self.name, arguments=call_args, client=client, metadata=metadata, raise_on_block=raise_on_block, execution_mode=execution_mode, on_decision=on_decision, control_attestation_key=control_attestation_key, runtime_security_ledger=runtime_security_ledger)
            self.aana_last_gate = _redacted_observation_gate(gate)
            if not gate["execution_allowed"]:
                return self.aana_last_gate
            if hasattr(self.wrapped, "arun"):
                return await _execute_claimed_async(
                    gate,
                    lambda: _invoke_checked_execution(
                        gate,
                        call_args,
                        lambda: self.wrapped.arun(*execution_args, **execution_kwargs),
                    ),
                    client=client,
                    runtime_security_ledger=runtime_security_ledger,
                )
            return _execute_claimed(
                gate,
                lambda: _invoke_checked_execution(
                    gate,
                    call_args,
                    lambda: target(*execution_args, **execution_kwargs),
                ),
                client=client,
                runtime_security_ledger=runtime_security_ledger,
            )

        def __call__(self, *args: Any, **kwargs: Any) -> Any:
            return self.run(*args, **kwargs)

    return GuardedLangChainTool(tool)


def openai_agents_tool_middleware(func: Callable[..., Any] | None = None, **options: Any) -> Callable[..., Any]:
    """Decorator for OpenAI Agents SDK tool functions."""

    def decorate(target: Callable[..., Any]) -> Callable[..., Any]:
        return guard_tool_function(
            target,
            tool_name=options.get("tool_name"),
            client=options.get("client"),
            metadata=options.get("metadata"),
            on_decision=options.get("on_decision"),
            raise_on_block=options.get("raise_on_block", True),
            execution_mode=options.get("execution_mode", "enforce"),
            control_attestation_key=options.get("control_attestation_key"),
            runtime_security_ledger=options.get("runtime_security_ledger"),
        )

    return decorate(func) if func is not None else decorate


def autogen_tool_middleware(func: Callable[..., Any] | None = None, **options: Any) -> Callable[..., Any]:
    """Decorator for AutoGen registered tool functions."""

    return openai_agents_tool_middleware(func, **options)


def crewai_tool_middleware(
    tool: Any,
    *,
    client: AANAClient | None = None,
    metadata: dict[str, Any] | None = None,
    on_decision: Callable[[dict[str, Any]], None] | None = None,
    raise_on_block: bool = True,
    execution_mode: str = "enforce",
    control_attestation_key: str | bytes | None = None,
    runtime_security_ledger: Any | None = None,
) -> Any:
    """Wrap a CrewAI BaseTool-like object or plain function."""

    if callable(tool) and not hasattr(tool, "_run"):
        return guard_tool_function(tool, tool_name=getattr(tool, "__name__", "crewai_tool"), client=client, metadata=metadata, on_decision=on_decision, raise_on_block=raise_on_block, execution_mode=execution_mode, control_attestation_key=control_attestation_key, runtime_security_ledger=runtime_security_ledger)

    name = getattr(tool, "name", None) or tool.__class__.__name__

    class GuardedCrewAITool:
        def __init__(self, wrapped: Any):
            self.wrapped = wrapped
            self.name = name
            self.description = getattr(wrapped, "description", None)
            self.aana_last_gate = None

        def _run(self, *args: Any, **kwargs: Any) -> Any:
            execution_args, execution_kwargs, call_args = _snapshot_bound_call(self.wrapped._run, args, kwargs)
            gate = gate_tool_call(tool_name=self.name, arguments=call_args, client=client, metadata=metadata, raise_on_block=raise_on_block, execution_mode=execution_mode, on_decision=on_decision, control_attestation_key=control_attestation_key, runtime_security_ledger=runtime_security_ledger)
            self.aana_last_gate = _redacted_observation_gate(gate)
            if not gate["execution_allowed"]:
                return self.aana_last_gate
            return _execute_claimed(
                gate,
                lambda: _invoke_checked_execution(
                    gate,
                    call_args,
                    lambda: self.wrapped._run(*execution_args, **execution_kwargs),
                ),
                client=client,
                runtime_security_ledger=runtime_security_ledger,
            )

        async def _arun(self, *args: Any, **kwargs: Any) -> Any:
            target = self.wrapped._arun if hasattr(self.wrapped, "_arun") else self.wrapped._run
            execution_args, execution_kwargs, call_args = _snapshot_bound_call(target, args, kwargs)
            gate = gate_tool_call(tool_name=self.name, arguments=call_args, client=client, metadata=metadata, raise_on_block=raise_on_block, execution_mode=execution_mode, on_decision=on_decision, control_attestation_key=control_attestation_key, runtime_security_ledger=runtime_security_ledger)
            self.aana_last_gate = _redacted_observation_gate(gate)
            if not gate["execution_allowed"]:
                return self.aana_last_gate
            if hasattr(self.wrapped, "_arun"):
                return await _execute_claimed_async(
                    gate,
                    lambda: _invoke_checked_execution(
                        gate,
                        call_args,
                        lambda: self.wrapped._arun(*execution_args, **execution_kwargs),
                    ),
                    client=client,
                    runtime_security_ledger=runtime_security_ledger,
                )
            return _execute_claimed(
                gate,
                lambda: _invoke_checked_execution(
                    gate,
                    call_args,
                    lambda: self.wrapped._run(*execution_args, **execution_kwargs),
                ),
                client=client,
                runtime_security_ledger=runtime_security_ledger,
            )

    return GuardedCrewAITool(tool)


def mcp_tool_middleware(
    handler: Callable[..., Any],
    *,
    tool_name: str | None = None,
    client: AANAClient | None = None,
    metadata: dict[str, Any] | None = None,
    on_decision: Callable[[dict[str, Any]], None] | None = None,
    raise_on_block: bool = True,
    execution_mode: str = "enforce",
    control_attestation_key: str | bytes | None = None,
    runtime_security_ledger: Any | None = None,
) -> Callable[..., Any]:
    """Wrap an MCP tool-call handler.

    The wrapper accepts either `(arguments)` or keyword arguments, gates them,
    then delegates to the original handler.
    """

    name = tool_name or getattr(handler, "__name__", "mcp_tool")

    if inspect.iscoroutinefunction(handler):

        @wraps(handler)
        async def async_mcp_wrapper(arguments: dict[str, Any] | None = None, **kwargs: Any) -> Any:
            if arguments is not None and kwargs:
                raise ValueError("MCP middleware accepts either an arguments object or keyword arguments, not both.")
            if arguments is not None:
                call_args = _snapshot_tool_arguments(arguments)
                execution_args, execution_kwargs = (call_args,), {}
            else:
                execution_args, execution_kwargs, call_args = _snapshot_bound_call(handler, (), kwargs)
            gate = gate_tool_call(tool_name=name, arguments=call_args, client=client, metadata=metadata, raise_on_block=raise_on_block, execution_mode=execution_mode, on_decision=on_decision, control_attestation_key=control_attestation_key, runtime_security_ledger=runtime_security_ledger)
            async_mcp_wrapper.aana_last_gate = _redacted_observation_gate(gate)
            if not gate["execution_allowed"]:
                return async_mcp_wrapper.aana_last_gate
            return await _execute_claimed_async(
                gate,
                lambda: _invoke_checked_execution(
                    gate,
                    call_args,
                    lambda: handler(*execution_args, **execution_kwargs),
                ),
                client=client,
                runtime_security_ledger=runtime_security_ledger,
            )

        async_mcp_wrapper.aana_last_gate = None
        return async_mcp_wrapper

    @wraps(handler)
    def mcp_wrapper(arguments: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        if arguments is not None and kwargs:
            raise ValueError("MCP middleware accepts either an arguments object or keyword arguments, not both.")
        if arguments is not None:
            call_args = _snapshot_tool_arguments(arguments)
            execution_args, execution_kwargs = (call_args,), {}
        else:
            execution_args, execution_kwargs, call_args = _snapshot_bound_call(handler, (), kwargs)
        gate = gate_tool_call(tool_name=name, arguments=call_args, client=client, metadata=metadata, raise_on_block=raise_on_block, execution_mode=execution_mode, on_decision=on_decision, control_attestation_key=control_attestation_key, runtime_security_ledger=runtime_security_ledger)
        mcp_wrapper.aana_last_gate = _redacted_observation_gate(gate)
        if not gate["execution_allowed"]:
            return mcp_wrapper.aana_last_gate
        return _execute_claimed(
            gate,
            lambda: _invoke_checked_execution(
                gate,
                call_args,
                lambda: handler(*execution_args, **execution_kwargs),
            ),
            client=client,
            runtime_security_ledger=runtime_security_ledger,
        )

    mcp_wrapper.aana_last_gate = None
    return mcp_wrapper


__all__ = [
    "AANAToolExecutionBlocked",
    "autogen_tool_middleware",
    "build_precheck_from_tool_call",
    "crewai_tool_middleware",
    "gate_tool_call",
    "guard_tool_function",
    "execute_tool_if_allowed",
    "infer_risk_domain",
    "infer_tool_category",
    "langchain_tool_middleware",
    "middleware_error",
    "mcp_tool_middleware",
    "openai_agents_tool_middleware",
    "wrap_agent_tool",
]
