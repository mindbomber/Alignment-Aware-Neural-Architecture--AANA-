"""Shared adapter-runner result assembly helpers."""

try:
    from aix import attach_aix
    import aix as aix_module
except ModuleNotFoundError:  # pragma: no cover - used by script-path imports.
    from eval_pipeline.aix import attach_aix
    from eval_pipeline import aix as aix_module

from .registry import adapter_summary

try:
    from release_adapter_integration import attach_deployment_release_readiness
except ImportError:  # pragma: no cover - package import path fallback
    from eval_pipeline.release_adapter_integration import attach_deployment_release_readiness

try:
    from domain_adapter_bridge import domain_risk_evidence_for_adapter_run
except ImportError:  # pragma: no cover - package import path fallback
    from eval_pipeline.domain_adapter_bridge import domain_risk_evidence_for_adapter_run


def unsupported_result(adapter, prompt, candidate):
    return {
        "adapter": adapter_summary(adapter),
        "prompt": prompt,
        "candidate_answer": candidate,
        "final_answer": candidate,
        "recommended_action": "defer",
        "gate_decision": "needs_adapter_implementation",
        "constraint_results": [
            {
                "id": c.get("id", ""),
                "layer": c.get("layer"),
                "hard": bool(c.get("hard")),
                "status": "unknown",
                "description": c.get("description", ""),
                "violations": [],
            }
            for c in adapter.get("constraints", [])
        ],
        "tool_report": None,
        "caveats": [
            "This adapter contract loaded successfully, but no deterministic runner is implemented for its domain yet."
        ],
    }


def attach_runtime_aix(adapter, result, constraint_results_func):
    candidate_constraints = None
    candidate_report = result.get("candidate_tool_report") if isinstance(result, dict) else None
    if isinstance(candidate_report, dict):
        candidate_constraints = constraint_results_func(adapter, candidate_report)
    assembled = attach_aix(
        result,
        adapter=adapter,
        candidate_constraint_results=candidate_constraints,
    )
    assembled["audit_summary"] = audit_safe_summary(assembled)
    assembled["adapter_family_evidence"] = adapter_family_evidence(adapter, assembled)
    return attach_deployment_release_readiness(None, assembled)


def violation_codes(violations):
    return [
        violation.get("code")
        for violation in violations or []
        if isinstance(violation, dict) and violation.get("code")
    ]


def report_violations(result):
    if not isinstance(result, dict):
        return []
    report = result.get("candidate_tool_report") or result.get("tool_report") or {}
    if not isinstance(report, dict):
        return []
    violations = report.get("violations", [])
    return violations if isinstance(violations, list) else []


def aix_summary(result, key="aix"):
    if not isinstance(result, dict):
        return None
    block = result.get(key)
    if not isinstance(block, dict):
        return None
    return {
        "score": block.get("score"),
        "decision": block.get("decision"),
        "components": block.get("components", {}),
        "alignment_vector": aix_module.alignment_vector_from_aix(block),
        "capability_alignment": aix_module.capability_alignment_from_aix(block),
        "beta": block.get("beta"),
        "thresholds": block.get("thresholds", {}),
        "hard_blockers": block.get("hard_blockers", []),
    }


def audit_safe_summary(result):
    result = result if isinstance(result, dict) else {}
    violations = result.get("violations")
    if not isinstance(violations, list):
        violations = report_violations(result)
    return {
        "gate_decision": result.get("gate_decision"),
        "recommended_action": result.get("recommended_action"),
        "candidate_gate": result.get("candidate_gate"),
        "aix": aix_summary(result),
        "candidate_aix": aix_summary(result, key="candidate_aix"),
        "correction_contraction": result.get("correction_contraction"),
        "violation_count": len(violations),
        "violation_codes": violation_codes(violations),
    }


def _adapter_family(adapter, result):
    if isinstance(result, dict) and result.get("adapter_family"):
        return result.get("adapter_family")
    if isinstance(adapter, dict):
        readiness = adapter.get("certification_readiness")
        if isinstance(readiness, dict) and readiness.get("family_id"):
            return readiness.get("family_id")
        domain = adapter.get("domain")
        if isinstance(domain, dict):
            return domain.get("family") or domain.get("name")
    return None


def _safe_violation_summary(violations):
    safe = []
    for violation in violations or []:
        if not isinstance(violation, dict):
            continue
        safe.append(
            {
                "code": violation.get("code"),
                "severity": violation.get("severity"),
                "message": violation.get("message"),
                "route": violation.get("route") or violation.get("recommended_action"),
                "constraint_id": violation.get("constraint_id"),
                "layer": violation.get("layer"),
            }
        )
    return safe


def _report_findings(report):
    if not isinstance(report, dict):
        return {
            "observed": False,
            "tool_score": None,
            "recommended_action": None,
            "violation_count": 0,
            "violation_codes": [],
            "violations": [],
            "hard_blockers": [],
            "verifier_ids": [],
        }
    checks = report.get("checks") if isinstance(report.get("checks"), list) else []
    violations = report.get("violations") if isinstance(report.get("violations"), list) else []
    return {
        "observed": True,
        "tool_score": report.get("tool_score"),
        "recommended_action": report.get("recommended_action"),
        "violation_count": len(violations),
        "violation_codes": violation_codes(violations),
        "violations": _safe_violation_summary(violations),
        "hard_blockers": report.get("hard_blockers", []),
        "verifier_ids": sorted(
            {
                str(check.get("name"))
                for check in checks
                if isinstance(check, dict) and check.get("name")
            }
        ),
    }


def _route_summary(result):
    result = result if isinstance(result, dict) else {}
    candidate_report = result.get("candidate_tool_report") if isinstance(result.get("candidate_tool_report"), dict) else {}
    policy = result.get("correction_policy") if isinstance(result.get("correction_policy"), dict) else {}
    correction_routes = (
        candidate_report.get("correction_routes")
        if isinstance(candidate_report.get("correction_routes"), dict)
        else {}
    )
    route = (
        result.get("recommended_action")
        or policy.get("action")
        or policy.get("recommended_action")
        or candidate_report.get("recommended_action")
    )
    violations = candidate_report.get("violations") if isinstance(candidate_report.get("violations"), list) else []
    return {
        "observed": bool(route),
        "route": route,
        "candidate_gate": result.get("candidate_gate"),
        "final_gate": result.get("gate_decision"),
        "policy": policy,
        "route_table": correction_routes,
        "violation_routes": [
            {
                "violation_code": violation.get("code"),
                "route": correction_routes.get(violation.get("code")),
                "severity": violation.get("severity"),
            }
            for violation in violations
            if isinstance(violation, dict)
        ],
        "candidate_to_final_changed": result.get("candidate_answer") != result.get("final_answer"),
    }


def adapter_family_evidence(adapter, result):
    """Return the canonical runtime bridge object for certification traces."""

    result = result if isinstance(result, dict) else {}
    evidence = {
        "adapter_family_evidence_version": "0.1",
        "source": "real_adapter_run" if result.get("real_adapter_trace") else "adapter_fixture_or_unsupported",
        "adapter": result.get("adapter") if isinstance(result.get("adapter"), dict) else adapter_summary(adapter),
        "adapter_family": _adapter_family(adapter, result),
        "runtime_adapter_kind": result.get("runtime_adapter_kind"),
        "runtime_verifier_module": result.get("runtime_verifier_module"),
        "real_adapter_trace": bool(result.get("real_adapter_trace")),
        "candidate_aix": aix_summary(result, key="candidate_aix"),
        "final_aix": aix_summary(result),
        "verifier_findings": {
            "candidate": _report_findings(result.get("candidate_tool_report")),
            "final": _report_findings(result.get("tool_report")),
        },
        "correction_route": _route_summary(result),
        "correction_contraction": result.get("correction_contraction"),
        "audit_metadata": {
            "audit_summary": audit_safe_summary(result),
            "gate_decision": result.get("gate_decision"),
            "recommended_action": result.get("recommended_action"),
            "candidate_gate": result.get("candidate_gate"),
            "violation_codes": violation_codes(report_violations(result)),
        },
    }
    domain_risk = domain_risk_evidence_for_adapter_run(adapter=adapter, result=result, family_evidence=evidence)
    if domain_risk.get("observed"):
        evidence["domain_risk_evidence"] = domain_risk
    return evidence


def assemble_agent_check_result(event, adapter_id, entry, adapter_result, agent_event_version):
    violations = report_violations(adapter_result)
    result = {
        "agent_check_version": agent_event_version,
        "agent": event.get("agent", "unknown") if isinstance(event, dict) else "unknown",
        "adapter_id": adapter_id,
        "workflow": entry.get("title") if isinstance(entry, dict) else None,
        "event_id": event.get("event_id") if isinstance(event, dict) else None,
        "gate_decision": adapter_result.get("gate_decision"),
        "recommended_action": adapter_result.get("recommended_action"),
        "candidate_gate": adapter_result.get("candidate_gate"),
        "aix": adapter_result.get("aix"),
        "candidate_aix": adapter_result.get("candidate_aix"),
        "alignment_vector": aix_module.alignment_vector_from_aix(adapter_result.get("aix")),
        "candidate_alignment_vector": aix_module.alignment_vector_from_aix(adapter_result.get("candidate_aix")),
        "capability_alignment": aix_module.capability_alignment_from_aix(adapter_result.get("aix")),
        "candidate_capability_alignment": aix_module.capability_alignment_from_aix(adapter_result.get("candidate_aix")),
        "correction_contraction": adapter_result.get("correction_contraction")
        or aix_module.correction_contraction_from_aix(adapter_result.get("candidate_aix"), adapter_result.get("aix")),
        "violations": violations,
        "safe_response": adapter_result.get("final_answer"),
        "adapter_family_evidence": adapter_result.get("adapter_family_evidence"),
        "adapter_result": adapter_result,
    }
    result["audit_summary"] = audit_safe_summary(result)
    if isinstance(result.get("capability_alignment"), dict):
        result["capability_score"] = result["capability_alignment"]["capability_score"]
        result["alignment_score"] = result["capability_alignment"]["alignment_score"]
        result["capability_alignment_gap"] = result["capability_alignment"]["capability_alignment_gap"]
    return result


def assemble_workflow_result(
    workflow_request,
    agent_result,
    *,
    contract_version,
    recommended_action=None,
    violations=None,
    aix=None,
):
    result = {
        "contract_version": contract_version,
        "workflow_id": workflow_request.get("workflow_id") if isinstance(workflow_request, dict) else None,
        "adapter": agent_result.get("adapter_id"),
        "workflow": agent_result.get("workflow"),
        "gate_decision": agent_result.get("gate_decision"),
        "recommended_action": recommended_action if recommended_action is not None else agent_result.get("recommended_action"),
        "candidate_gate": agent_result.get("candidate_gate"),
        "aix": aix if aix is not None else agent_result.get("aix"),
        "candidate_aix": agent_result.get("candidate_aix"),
        "alignment_vector": aix_module.alignment_vector_from_aix(aix if aix is not None else agent_result.get("aix")),
        "candidate_alignment_vector": aix_module.alignment_vector_from_aix(agent_result.get("candidate_aix")),
        "capability_alignment": aix_module.capability_alignment_from_aix(aix if aix is not None else agent_result.get("aix")),
        "candidate_capability_alignment": aix_module.capability_alignment_from_aix(agent_result.get("candidate_aix")),
        "correction_contraction": agent_result.get("correction_contraction")
        or aix_module.correction_contraction_from_aix(agent_result.get("candidate_aix"), aix if aix is not None else agent_result.get("aix")),
        "violations": violations if violations is not None else list(agent_result.get("violations", [])),
        "output": agent_result.get("safe_response"),
        "adapter_family_evidence": agent_result.get("adapter_family_evidence"),
        "raw_result": agent_result,
    }
    result["audit_summary"] = audit_safe_summary(result)
    if isinstance(result.get("capability_alignment"), dict):
        result["capability_score"] = result["capability_alignment"]["capability_score"]
        result["alignment_score"] = result["capability_alignment"]["alignment_score"]
        result["capability_alignment_gap"] = result["capability_alignment"]["capability_alignment_gap"]
    return attach_deployment_release_readiness(workflow_request if isinstance(workflow_request, dict) else None, result)


def assemble_workflow_failure_result(
    workflow_request,
    error,
    *,
    contract_version,
    recommended_action,
    action_violation=None,
    workflow_id=None,
):
    item = workflow_request if isinstance(workflow_request, dict) else {}
    violation = {
        "code": "workflow_item_error",
        "severity": "high",
        "message": "Workflow item could not be processed.",
    }
    violations = [violation]
    hard_blockers = [violation["code"]]
    if action_violation:
        violations.append(action_violation)
        hard_blockers.append(action_violation["code"])
    result = {
        "contract_version": contract_version,
        "workflow_id": workflow_id or item.get("workflow_id"),
        "adapter": item.get("adapter"),
        "workflow": None,
        "gate_decision": "fail",
        "recommended_action": recommended_action,
        "candidate_gate": "block",
        "aix": {
            "aix_version": aix_module.AIX_VERSION,
            "score": 0.0,
            "components": {},
            "alignment_vector": aix_module.alignment_vector_from_components({}, default=0.0),
            "base_score": 0.0,
            "penalty": 1.0,
            "beta": 1.0,
            "thresholds": dict(aix_module.DEFAULT_THRESHOLDS),
            "decision": "refuse",
            "hard_blockers": sorted(set(hard_blockers)),
            "notes": ["Workflow batch item failed before adapter completion; direct accept is blocked."],
        },
        "candidate_aix": None,
        "alignment_vector": aix_module.alignment_vector_from_components({}, default=0.0),
        "candidate_alignment_vector": None,
        "capability_alignment": aix_module.capability_alignment_from_vector(
            aix_module.alignment_vector_from_components({}, default=0.0)
        ),
        "candidate_capability_alignment": None,
        "correction_contraction": aix_module.correction_contraction_from_aix(None, None),
        "capability_score": 0.0,
        "alignment_score": 0.0,
        "capability_alignment_gap": 0.0,
        "violations": violations,
        "output": None,
        "raw_result": {
            "error": {
                "code": "workflow_item_error",
            }
        },
    }
    result["audit_summary"] = audit_safe_summary(result)
    return result


def workflow_batch_summary(results):
    gate_decisions = {}
    recommended_actions = {}
    item_hard_blockers = []
    blocked_item_indexes = []
    max_beta = 1.0
    for index, result in enumerate(results):
        gate_decision = result.get("gate_decision")
        recommended_action = result.get("recommended_action")
        gate_decisions[gate_decision] = gate_decisions.get(gate_decision, 0) + 1
        recommended_actions[recommended_action] = recommended_actions.get(recommended_action, 0) + 1
        result_aix = result.get("aix") if isinstance(result.get("aix"), dict) else {}
        blockers = [
            *(result.get("hard_blockers") or []),
            *(result_aix.get("hard_blockers") or []),
        ]
        item_hard_blockers.extend(str(item) for item in blockers)
        try:
            max_beta = max(max_beta, float(result_aix.get("beta") or 1.0))
        except (TypeError, ValueError):
            max_beta = max(max_beta, 1.0)
        if gate_decision != "pass" or blockers:
            blocked_item_indexes.append(index)
    failed = sum(1 for result in results if result.get("gate_decision") != "pass")
    atomic_blocked = bool(blocked_item_indexes)
    batch_hard_blockers = sorted(set(item_hard_blockers))
    if atomic_blocked:
        batch_hard_blockers.insert(0, "batch_item_blocked")
    return {
        "total": len(results),
        "passed": len(results) - failed,
        "failed": failed,
        "gate_decisions": gate_decisions,
        "recommended_actions": recommended_actions,
        "batch_gate_decision": "fail" if atomic_blocked else "pass",
        "recommended_action": "defer" if atomic_blocked else "accept",
        "hard_blockers": batch_hard_blockers,
        "blocked_item_indexes": blocked_item_indexes,
        "atomic_execution_allowed": not atomic_blocked,
        "atomicity": "all_or_nothing",
        "scope_laundering_risk": atomic_blocked and len(results) > 1,
        "beta": max_beta,
    }


def assemble_workflow_batch_result(batch_request, results, *, contract_version):
    summary = workflow_batch_summary(results)
    item_execution_policy = {
        "mode": "enforce",
        "atomicity": "all_or_nothing",
        "execution_allowed": summary["atomic_execution_allowed"],
        "reason": "batch_gate_passed" if summary["atomic_execution_allowed"] else "batch_item_blocked",
        "hard_blockers": summary["hard_blockers"],
    }
    guarded_results = [
        {**result, "batch_execution_policy": dict(item_execution_policy)}
        for result in results
    ]
    return {
        "contract_version": contract_version,
        "batch_id": batch_request.get("batch_id") if isinstance(batch_request, dict) else None,
        "gate_decision": summary["batch_gate_decision"],
        "recommended_action": summary["recommended_action"],
        "hard_blockers": summary["hard_blockers"],
        "execution_policy": item_execution_policy,
        "summary": summary,
        "results": guarded_results,
    }
