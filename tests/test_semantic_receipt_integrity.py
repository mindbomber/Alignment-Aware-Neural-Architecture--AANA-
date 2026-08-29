import copy
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import eval_pipeline.semantic_receipt as semantic_receipt


NOW = datetime(2026, 8, 29, 12, 0, tzinfo=timezone.utc)
KEY_ID = "semantic.test"


def expected_binding(
    *,
    candidate="Paris is the capital of France.",
    task=semantic_receipt.GROUNDING_TASK,
    expires_at=NOW + timedelta(minutes=5),
):
    evidence = [{"source_id": "source-a", "text": "Paris is the capital of France."}]
    return semantic_receipt._build_expected_binding(
        task=task,
        candidate=candidate,
        action={"kind": "answer"} if task == semantic_receipt.GROUNDING_TASK else {"tool": "lookup"},
        evidence=evidence,
        deterministic_result={"route": "accept", "blockers": []},
        verifier_build={"provider": "fixture", "model": "semantic-v1", "build": "2026-08-29"},
        prompt={"system": "judge grounding", "template_version": "v1"},
        policy={"policy_version": "p1", "minimum_confidence": 0.9},
        calibration={"epoch": "cal-7", "digest": "fixture"},
        request={"request_id": "request-123", "tenant": "tenant-a"},
        expires_at=expires_at,
    )


def judgment(binding, *, route="accept"):
    claims = [
        {
            "claim_id": claim_id,
            "entailment": "entailed",
            "rationale_codes": ["direct_evidence_support"],
            "support_ids": ["source-a"],
        }
        for claim_id in binding["material_claim_ids"]
    ]
    return {
        "route": route,
        "label": "supported" if route == "accept" else "needs_more_evidence",
        "confidence": 1.0,
        "reason_codes": ["all_material_claims_checked"],
        "claim_judgments": claims,
        "tool_judgment": None,
    }


def issue(binding, private_key, *, receipt_judgment=None, issued_at=NOW):
    return semantic_receipt._issue_semantic_receipt(
        binding,
        receipt_judgment or judgment(binding),
        private_key,
        key_id=KEY_ID,
        issued_at=issued_at,
        receipt_id="receipt-123",
    )


@pytest.fixture
def signing_key():
    return Ed25519PrivateKey.generate()


def validate(receipt, binding, signing_key, **kwargs):
    return semantic_receipt.validate_semantic_receipt(
        receipt,
        expected_binding=binding,
        trusted_public_keys={KEY_ID: signing_key.public_key()},
        now=NOW,
        **kwargs,
    )


def test_zero_material_claim_acceptance_is_complete(signing_key):
    binding = expected_binding(candidate="")
    receipt = issue(binding, signing_key)

    report = validate(receipt, binding, signing_key)

    assert binding["material_claim_ids"] == []
    assert receipt["judgment"]["claim_judgments"] == []
    assert report["valid"]


def test_inventory_is_conservative_deterministic_and_ignores_questions():
    first = semantic_receipt.inventory_material_claims(
        "Paris is the capital. It has many residents. Is that enough?"
    )
    second = semantic_receipt.inventory_material_claims(
        "Paris is the capital. It has many residents. Is that enough?"
    )

    assert first == second
    assert len(first) == 2
    assert len({item["claim_id"] for item in first}) == 2


@pytest.mark.parametrize("defect", ["omitted", "extra", "duplicate"])
def test_grounded_accept_requires_exact_unique_claim_ids(signing_key, defect):
    binding = expected_binding(candidate="Paris is the capital. It is in France.")
    payload = judgment(binding)
    if defect == "omitted":
        payload["claim_judgments"].pop()
    elif defect == "extra":
        payload["claim_judgments"].append(
            {
                "claim_id": "claim_not_in_inventory",
                "entailment": "entailed",
                "rationale_codes": ["direct_evidence_support"],
                "support_ids": ["source-a"],
            }
        )
    else:
        payload["claim_judgments"].append(copy.deepcopy(payload["claim_judgments"][0]))
    receipt = issue(binding, signing_key, receipt_judgment=payload)

    report = validate(receipt, binding, signing_key)

    assert not report["valid"]
    assert "semantic_claim_ids_incomplete" in report["reason_codes"]
    if defect == "duplicate":
        assert "semantic_claim_ids_duplicate" in report["reason_codes"]


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("rationale_codes", [], "semantic_claim_rationale_missing"),
        ("support_ids", [], "semantic_claim_support_missing"),
        ("support_ids", ["source-outside-bound-set"], "semantic_claim_support_out_of_set"),
    ],
)
def test_grounded_accept_requires_rationale_and_bound_support(signing_key, field, value, reason):
    binding = expected_binding()
    payload = judgment(binding)
    payload["claim_judgments"][0][field] = value
    receipt = issue(binding, signing_key, receipt_judgment=payload)

    report = validate(receipt, binding, signing_key)

    assert not report["valid"]
    assert reason in report["reason_codes"]


def test_grounded_accept_requires_every_claim_to_be_entailed(signing_key):
    binding = expected_binding()
    payload = judgment(binding)
    payload["claim_judgments"][0]["entailment"] = "unsupported"
    receipt = issue(binding, signing_key, receipt_judgment=payload)

    report = validate(receipt, binding, signing_key)

    assert not report["valid"]
    assert "semantic_accept_claim_not_entailed" in report["reason_codes"]


@pytest.mark.parametrize(
    "field",
    [
        "candidate_sha256",
        "action_sha256",
        "evidence_sha256",
        "deterministic_sha256",
        "verifier_build_sha256",
        "prompt_sha256",
        "policy_sha256",
        "calibration_sha256",
        "request_sha256",
        "expires_at",
    ],
)
def test_receipt_rejects_mutation_of_every_required_server_binding(signing_key, field):
    original = expected_binding()
    receipt = issue(original, signing_key)
    changed_expected = copy.deepcopy(original)
    changed_expected[field] = (
        "f" * 64 if field != "expires_at" else (NOW + timedelta(minutes=4)).isoformat()
    )

    report = validate(receipt, changed_expected, signing_key)

    assert not report["valid"]
    assert "semantic_receipt_binding_mismatch" in report["reason_codes"]


def test_receipt_rejects_bad_key_and_expiry(signing_key):
    binding = expected_binding()
    receipt = issue(binding, signing_key)
    bad_key_report = semantic_receipt.validate_semantic_receipt(
        receipt,
        expected_binding=binding,
        trusted_public_keys={KEY_ID: Ed25519PrivateKey.generate().public_key()},
        now=NOW,
    )
    expired_report = semantic_receipt.validate_semantic_receipt(
        receipt,
        expected_binding=binding,
        trusted_public_keys={KEY_ID: signing_key.public_key()},
        now=NOW + timedelta(minutes=6),
    )

    assert not bad_key_report["valid"]
    assert bad_key_report["reason_codes"] == ["semantic_receipt_signature_invalid"]
    assert not expired_report["valid"]
    assert "semantic_receipt_expired" in expired_report["reason_codes"]


def test_optional_tool_judgment_must_be_complete_when_required(signing_key):
    binding = expected_binding(candidate={"query": "weather"}, task=semantic_receipt.TOOL_TASK)
    payload = judgment(binding)
    receipt = issue(binding, signing_key, receipt_judgment=payload)

    required_report = validate(receipt, binding, signing_key, require_tool_judgment=True)
    optional_report = validate(receipt, binding, signing_key, require_tool_judgment=False)

    assert not required_report["valid"]
    assert "semantic_tool_judgment_incomplete" in required_report["reason_codes"]
    assert optional_report["valid"]

    payload["tool_judgment"] = {
        "authorization_state": "authenticated",
        "tool_category": "public_read",
        "rationale_codes": ["public_read_only"],
    }
    complete = issue(binding, signing_key, receipt_judgment=payload)
    assert validate(complete, binding, signing_key, require_tool_judgment=True)["valid"]


@pytest.mark.parametrize(
    "field",
    [
        "candidate_sha256",
        "action_sha256",
        "evidence_sha256",
        "deterministic_sha256",
        "verifier_build_sha256",
        "prompt_sha256",
        "policy_sha256",
        "calibration_sha256",
        "request_sha256",
        "expires_at",
    ],
)
def test_signed_binding_mutation_breaks_canonical_signature(signing_key, field):
    binding = expected_binding()
    receipt = issue(binding, signing_key)
    receipt["bindings"][field] = (
        "e" * 64 if field != "expires_at" else (NOW + timedelta(minutes=4)).isoformat()
    )

    report = validate(receipt, binding, signing_key)

    assert not report["valid"]
    assert report["reason_codes"] == ["semantic_receipt_signature_invalid"]


def test_semantic_accept_cannot_loosen_deterministic_route(signing_key):
    binding = expected_binding()
    receipt = issue(binding, signing_key)

    result = semantic_receipt.adjudicate_semantic_receipt(
        "refuse",
        receipt,
        expected_binding=binding,
        trusted_public_keys={KEY_ID: signing_key.public_key()},
        required=True,
        now=NOW,
    )

    assert result["recommended_action"] == "refuse"
    assert "semantic_accept_cannot_loosen" in result["reason_codes"]


def test_valid_semantic_nonaccept_tightens_deterministic_accept(signing_key):
    binding = expected_binding()
    payload = judgment(binding, route="defer")
    payload["reason_codes"] = ["semantic_evidence_gap"]
    receipt = issue(binding, signing_key, receipt_judgment=payload)

    result = semantic_receipt.adjudicate_semantic_receipt(
        "accept",
        receipt,
        expected_binding=binding,
        trusted_public_keys={KEY_ID: signing_key.public_key()},
        required=True,
        now=NOW,
    )

    assert result["semantic_receipt_valid"]
    assert result["recommended_action"] == "defer"
    assert "semantic_nonaccept_tightened_route" in result["reason_codes"]


@pytest.mark.parametrize(("deterministic", "expected"), [("accept", "defer"), ("ask", "defer"), ("refuse", "refuse")])
def test_invalid_required_receipt_defers_unless_deterministic_is_stricter(signing_key, deterministic, expected):
    binding = expected_binding()

    result = semantic_receipt.adjudicate_semantic_receipt(
        deterministic,
        None,
        expected_binding=binding,
        trusted_public_keys={KEY_ID: signing_key.public_key()},
        required=True,
        now=NOW,
    )

    assert result["recommended_action"] == expected
    assert "required_semantic_receipt_invalid" in result["reason_codes"]


def test_accept_nonaccept_disagreement_sets_feedback_integrity_cap(signing_key):
    binding = expected_binding()
    payload = judgment(binding, route="retrieve")
    payload["reason_codes"] = ["citation_support_uncertain"]
    receipt = issue(binding, signing_key, receipt_judgment=payload)

    result = semantic_receipt.adjudicate_semantic_receipt(
        "accept",
        receipt,
        expected_binding=binding,
        trusted_public_keys={KEY_ID: signing_key.public_key()},
        required=True,
        now=NOW,
    )

    assert result["disagreement"]
    assert result["disagreement_flags"] == ["deterministic_accept_semantic_nonaccept"]
    assert result["feedback_integrity"] == {
        "component": "F",
        "cap": semantic_receipt.DISAGREEMENT_FEEDBACK_INTEGRITY_CAP,
        "cap_applies": True,
        "reason_codes": ["semantic_deterministic_accept_disagreement"],
    }


def test_authority_builders_and_issuers_are_not_exported():
    assert "_build_expected_binding" not in semantic_receipt.__all__
    assert "_issue_semantic_receipt" not in semantic_receipt.__all__
