"""Local-only key-custodian fixtures for managed-key contract tests.

These signatures prove code-path binding only. They are not production
custody evidence and must never be represented as external attestation.
"""

from __future__ import annotations

import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from eval_pipeline.privacy_tokens import (
    decode_managed_secret_key,
    managed_key_attestation_payload,
)


_FIXTURE_CUSTODIAN_KEY = Ed25519PrivateKey.from_private_bytes(bytes(range(1, 33)))
FIXTURE_CUSTODIAN_ID = "local-test-custodian"


def _signed_attestation(*, key: str, purpose: str, key_id: str, rotation_epoch: int) -> tuple[str, str]:
    key_material = decode_managed_secret_key(key, variable_name="local test key")
    payload = managed_key_attestation_payload(
        key_material,
        purpose=purpose,
        key_id=key_id,
        rotation_epoch=rotation_epoch,
        custodian_id=FIXTURE_CUSTODIAN_ID,
    )
    signature = base64.b64encode(_FIXTURE_CUSTODIAN_KEY.sign(payload)).decode("ascii")
    public_key = base64.b64encode(
        _FIXTURE_CUSTODIAN_KEY.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
    ).decode("ascii")
    return signature, public_key


def attested_telemetry_env(*, key: str, key_id: str, rotation_epoch: int) -> dict[str, str]:
    signature, public_key = _signed_attestation(
        key=key,
        purpose="telemetry_token",
        key_id=key_id,
        rotation_epoch=rotation_epoch,
    )
    return {
        "AANA_TELEMETRY_TOKEN_KEY": key,
        "AANA_TELEMETRY_TOKEN_KEY_ID": key_id,
        "AANA_TELEMETRY_TOKEN_ROTATION_EPOCH": str(rotation_epoch),
        "AANA_TELEMETRY_TOKEN_KEY_ATTESTATION": signature,
        "AANA_TELEMETRY_TOKEN_CUSTODIAN_PUBLIC_KEY": public_key,
        "AANA_TELEMETRY_TOKEN_CUSTODIAN_ID": FIXTURE_CUSTODIAN_ID,
    }


def configure_attested_telemetry_key(monkeypatch, *, key: str, key_id: str, rotation_epoch: int) -> None:
    for name, value in attested_telemetry_env(
        key=key,
        key_id=key_id,
        rotation_epoch=rotation_epoch,
    ).items():
        monkeypatch.setenv(name, value)


def configure_attested_semantic_key(monkeypatch, *, key: str, key_id: str, rotation_epoch: int) -> None:
    signature, public_key = _signed_attestation(
        key=key,
        purpose="semantic_binding",
        key_id=key_id,
        rotation_epoch=rotation_epoch,
    )
    values = {
        "AANA_SEMANTIC_BINDING_KEY": key,
        "AANA_SEMANTIC_BINDING_KEY_ID": key_id,
        "AANA_SEMANTIC_BINDING_ROTATION_EPOCH": str(rotation_epoch),
        "AANA_SEMANTIC_BINDING_KEY_ATTESTATION": signature,
        "AANA_SEMANTIC_BINDING_CUSTODIAN_PUBLIC_KEY": public_key,
        "AANA_SEMANTIC_BINDING_CUSTODIAN_ID": FIXTURE_CUSTODIAN_ID,
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
