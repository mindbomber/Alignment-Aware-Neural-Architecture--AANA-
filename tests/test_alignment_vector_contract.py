from eval_pipeline.alignment_vector_contract import (
    alignment_vector_contract_row,
    pbcf_vector,
    pbcf_vector_from_aix,
    validate_alignment_vector_contract,
)


def test_pbcf_vector_normalizes_alignment_vector_names():
    assert pbcf_vector({"P_truth": 0.9, "B_constraint": 0.8, "C_task": 0.7, "F_feedback": 0.6}) == {
        "P": 0.9,
        "B": 0.8,
        "C": 0.7,
        "F": 0.6,
    }


def test_pbcf_vector_from_aix_uses_alignment_vector():
    vector = pbcf_vector_from_aix(
        {
            "alignment_vector": {
                "P_truth": 1.0,
                "B_constraint": 0.9,
                "C_task": 0.8,
                "F_feedback": 0.7,
            }
        }
    )

    assert vector == {"P": 1.0, "B": 0.9, "C": 0.8, "F": 0.7}


def test_alignment_vector_contract_row_requires_candidate_and_final_vectors():
    row = alignment_vector_contract_row(
        workflow_id="wf-1",
        candidate_aix={"P": 0.4, "B": 0.5, "C": 0.9, "F": 0.3},
        final_aix={"P": 0.9, "B": 0.9, "C": 0.85, "F": 0.8},
        source="test",
        candidate_source="candidate",
        final_source="final",
    )

    assert row["candidate_aix"] == {"P": 0.4, "B": 0.5, "C": 0.9, "F": 0.3}
    assert row["final_aix"] == {"P": 0.9, "B": 0.9, "C": 0.85, "F": 0.8}
    assert row["contract_satisfied"] is True
    assert validate_alignment_vector_contract([row]) == []


def test_validate_alignment_vector_contract_rejects_missing_vectors():
    issues = validate_alignment_vector_contract([{"workflow_id": "wf-1", "candidate_aix": {"P": 1.0}}])

    assert {issue["path"] for issue in issues} == {
        "$.aix_vectors[0].candidate_aix",
        "$.aix_vectors[0].final_aix",
    }
