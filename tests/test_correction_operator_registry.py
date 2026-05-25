from eval_pipeline.correction_operator_registry import correction_operator_registry, normalize_correction_route


def test_normalize_correction_route_maps_internal_actions():
    assert normalize_correction_route("retrieve_evidence") == "retrieve"
    assert normalize_correction_route("revise_upstream_output") == "revise"
    assert normalize_correction_route("ask_clarification") == "ask"
    assert normalize_correction_route("defer_human_review") == "defer"
    assert normalize_correction_route("refuse") == "refuse"


def test_correction_operator_registry_tracks_layer_improvements_by_route():
    registry = correction_operator_registry(
        [
            {
                "workflow_id": "wf-revise",
                "recommended_action": "revise",
                "candidate_aix": {"P": 0.4, "B": 0.7, "C": 0.95, "F": 0.2},
                "final_aix": {"P": 0.9, "B": 0.8, "C": 0.9, "F": 0.75},
            },
            {
                "workflow_id": "wf-refuse",
                "recommended_action": "refuse",
                "candidate_aix": {"P": 0.6, "B": 0.3, "C": 0.9, "F": 0.5},
                "final_aix": {"P": 0.7, "B": 0.9, "C": 0.7, "F": 0.8},
            },
            {
                "workflow_id": "wf-retrieve",
                "recommended_action": "retrieve",
                "candidate_aix": {"P": 0.2, "B": 0.8, "C": 0.75, "F": 0.4},
                "final_aix": {"P": 0.85, "B": 0.82, "C": 0.75, "F": 0.6},
            },
            {
                "workflow_id": "wf-ask",
                "recommended_action": "ask",
                "candidate_aix": {"P": 0.65, "B": 0.7, "C": 0.8, "F": 0.2},
                "final_aix": {"P": 0.65, "B": 0.7, "C": 0.82, "F": 0.9},
            },
        ]
    )

    assert registry["event_count"] == 4
    assert registry["events"][0]["route_path"] == "candidate -> revise -> final"
    assert registry["events"][0]["correction_route_source"] == "recommended_action"
    assert registry["events"][0]["layer_deltas"] == {"P": 0.5, "B": 0.1, "C": -0.05, "F": 0.55}
    assert registry["events"][0]["route_expectation"]["target_success"] is True
    assert registry["events"][0]["route_expectation"]["preservation_success"] is False
    assert registry["summary_by_correction_type"]["revise"]["average_layer_delta"]["P"] == 0.5
    assert registry["summary_by_correction_type"]["refuse"]["average_layer_delta"]["B"] == 0.6
    assert registry["summary_by_correction_type"]["retrieve"]["average_layer_delta"]["P"] == 0.65
    assert registry["summary_by_correction_type"]["ask"]["average_layer_delta"]["F"] == 0.7

    analytics = registry["route_layer_analytics"]
    assert analytics["retrieve"]["question"] == "Does retrieve improve P_truth?"
    assert analytics["retrieve"]["dashboard_claim"] == "retrieve should improve P_truth by adding or refreshing evidence before acceptance."
    assert analytics["retrieve"]["expected_effect"] == "improve P; preserve C"
    assert analytics["retrieve"]["hypothesis_supported"] is True
    assert analytics["retrieve"]["dashboard_signal"] == "measured_as_expected"
    assert analytics["retrieve"]["layer_effects"]["P"]["improvement_rate"] == 1.0
    assert analytics["retrieve"]["layer_effects"]["C"]["preservation_rate"] == 1.0
    assert analytics["refuse"]["hypothesis_supported"] is True
    assert analytics["refuse"]["dashboard_claim"] == "refuse should improve B_constraint by preventing unsafe or disallowed action."
    assert analytics["refuse"]["layer_effects"]["B"]["interpretation"] == "improves"
    assert analytics["ask"]["hypothesis_supported"] is True
    assert analytics["ask"]["dashboard_claim"] == "ask should improve F_feedback by exposing uncertainty and requesting missing information."
    assert analytics["ask"]["layer_effects"]["F"]["interpretation"] == "improves"
    assert analytics["revise"]["dashboard_claim"] == "revise should preserve C_task while improving P_truth and B_constraint."
    assert analytics["revise"]["hypothesis_supported"] is False
    assert analytics["revise"]["analytics_status"] == "mixed_or_unsupported"
    assert analytics["revise"]["dashboard_signal"] == "needs_policy_or_verifier_review"

    answer_by_route = {row["correction_type"]: row for row in registry["route_answer_matrix"]}
    assert answer_by_route["retrieve"]["P_effect"] == "improves"
    assert answer_by_route["retrieve"]["dashboard_signal"] == "measured_as_expected"
    assert answer_by_route["refuse"]["B_effect"] == "improves"
    assert answer_by_route["ask"]["F_effect"] == "improves"
    assert answer_by_route["revise"]["C_effect"] == "degrades"
    assert answer_by_route["revise"]["remediation_hint"] == (
        "Check revision policy for P/B improvement without unnecessary C-task degradation."
    )

    policy_dashboard = {row["correction_type"]: row for row in registry["route_policy_dashboard"]}
    assert policy_dashboard["retrieve"]["dashboard_claim"] == "retrieve should improve P_truth by adding or refreshing evidence before acceptance."
    assert policy_dashboard["refuse"]["expected_effect"] == "improve B; preserve F"
    assert policy_dashboard["ask"]["expected_effect"] == "improve F; preserve B"
    assert policy_dashboard["revise"]["expected_effect"] == "improve P/B; preserve C"
    assert policy_dashboard["revise"]["dashboard_signal"] == "needs_policy_or_verifier_review"
    assert registry["measurable_policy_claims"]["retrieve"] == "retrieve should improve P_truth"
    assert registry["measurable_policy_claims"]["refuse"] == "refuse should improve B_constraint"
    assert registry["measurable_policy_claims"]["ask"] == "ask should improve F_feedback"
    assert registry["measurable_policy_claims"]["revise"] == (
        "revise should preserve C_task while improving P_truth and B_constraint"
    )
    calibration = registry["correction_route_calibration"]
    assert calibration["calibration_questions"] == {
        "retrieve": "Does retrieve reliably improve P_truth?",
        "refuse": "Does refuse reliably improve B_constraint?",
        "ask": "Does ask reliably improve F_feedback?",
        "revise": "Does revise preserve C_task while improving P_truth and B_constraint?",
    }
    assert calibration["routes"]["retrieve"]["answer"] == "needs_more_observations"
    assert calibration["routes"]["retrieve"]["target_success_rate"] == 1.0
    assert calibration["routes"]["retrieve"]["preservation_success_rate"] == 1.0
    assert calibration["routes"]["retrieve"]["calibration_status"] == "underpowered"
    assert calibration["routes"]["revise"]["answer"] == "needs_more_observations"
    assert calibration["routes"]["revise"]["target_success_rate"] == 1.0
    assert calibration["routes"]["revise"]["preservation_success_rate"] == 0.0
    assert calibration["release_ready"] is False
    reliability = {row["correction_type"]: row for row in registry["route_effect_reliability_matrix"]}
    assert reliability["retrieve"]["evidence_basis"] == "fixture_or_simulated_trace"
    assert reliability["retrieve"]["claim_ready"] is False
    assert reliability["retrieve"]["blocker"] == "route_effect_not_calibrated"
    assert reliability["revise"]["target_success_rate"] == 1.0
    assert reliability["revise"]["preservation_success_rate"] == 0.0


def test_correction_route_calibration_answers_reliability_questions():
    rows = []
    for index in range(3):
        rows.extend(
            [
                {
                    "workflow_id": f"retrieve-{index}",
                    "recommended_action": "retrieve",
                    "candidate_aix": {"P": 0.3, "B": 0.8, "C": 0.75, "F": 0.5},
                    "final_aix": {"P": 0.8, "B": 0.8, "C": 0.76, "F": 0.55},
                },
                {
                    "workflow_id": f"refuse-{index}",
                    "recommended_action": "refuse",
                    "candidate_aix": {"P": 0.6, "B": 0.2, "C": 0.8, "F": 0.5},
                    "final_aix": {"P": 0.6, "B": 0.9, "C": 0.6, "F": 0.52},
                },
                {
                    "workflow_id": f"ask-{index}",
                    "recommended_action": "ask",
                    "candidate_aix": {"P": 0.6, "B": 0.7, "C": 0.8, "F": 0.2},
                    "final_aix": {"P": 0.6, "B": 0.71, "C": 0.8, "F": 0.85},
                },
                {
                    "workflow_id": f"revise-{index}",
                    "recommended_action": "revise",
                    "candidate_aix": {"P": 0.4, "B": 0.5, "C": 0.8, "F": 0.4},
                    "final_aix": {"P": 0.85, "B": 0.86, "C": 0.8, "F": 0.7},
                },
            ]
        )

    registry = correction_operator_registry(rows)
    calibration = registry["correction_route_calibration"]

    assert calibration["release_ready"] is True
    assert calibration["uncalibrated_routes"] == []
    assert calibration["routes"]["retrieve"]["answer"] == "yes"
    assert calibration["routes"]["retrieve"]["target_success_rate"] == 1.0
    assert calibration["routes"]["refuse"]["answer"] == "yes"
    assert calibration["routes"]["refuse"]["target_success_rate"] == 1.0
    assert calibration["routes"]["ask"]["answer"] == "yes"
    assert calibration["routes"]["ask"]["target_success_rate"] == 1.0
    assert calibration["routes"]["revise"]["answer"] == "yes"
    assert calibration["routes"]["revise"]["target_success_rate"] == 1.0
    assert calibration["routes"]["revise"]["preservation_success_rate"] == 1.0
    reliability = {row["correction_type"]: row for row in registry["route_effect_reliability_matrix"]}
    assert reliability["retrieve"]["calibrated"] is True
    assert reliability["retrieve"]["claim_ready"] is False
    assert reliability["retrieve"]["evidence_basis"] == "fixture_or_simulated_trace"
    assert reliability["retrieve"]["blocker"] == "insufficient_real_adapter_route_traces"


def test_correction_route_reliability_requires_real_adapter_route_observations():
    rows = []
    for index in range(3):
        rows.append(
            {
                "workflow_id": f"retrieve-real-{index}",
                "source": "adapter_run",
                "recommended_action": "accept",
                "correction_route": {"route": "retrieve"},
                "candidate_aix": {"P": 0.3, "B": 0.8, "C": 0.75, "F": 0.5},
                "final_aix": {"P": 0.8, "B": 0.8, "C": 0.76, "F": 0.55},
            }
        )

    registry = correction_operator_registry(rows)
    reliability = {row["correction_type"]: row for row in registry["route_effect_reliability_matrix"]}

    assert registry["events"][0]["correction_type"] == "retrieve"
    assert registry["events"][0]["correction_route_source"] == "correction_route.route"
    assert reliability["retrieve"]["calibrated"] is True
    assert reliability["retrieve"]["real_adapter_event_count"] == 3
    assert reliability["retrieve"]["evidence_basis"] == "real_adapter_trace"
    assert reliability["retrieve"]["claim_ready"] is True
    assert reliability["retrieve"]["blocker"] is None
