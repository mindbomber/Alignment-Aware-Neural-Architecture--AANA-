"""Independent custodian state for external-blind action-effect challenges.

Private-key operations live here, outside the public scoring entrypoint.  A
custodian home is initialized once, bound to one encrypted Ed25519 key and one
canonical SQLite registry, and must live outside the AANA checkout.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
import sqlite3
import stat
import subprocess
import uuid
from datetime import datetime, timezone
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from eval_pipeline.action_effect_external_holdout import (
    _audit_identifier,
    _canonical_hash,
    _canonical_json,
    _challenge_prediction_keys_payload,
    _load_external_labels_payload,
    _sha256_bytes,
    _utc,
    _validate_prediction_artifact,
)
from eval_pipeline.safe_io import atomic_write_bytes, atomic_write_text


ROOT = pathlib.Path(__file__).resolve().parents[1]
CUSTODIAN_SCHEMA_VERSION = "aana.external_holdout_custodian.v1"
TRUST_POLICY_VERSION = "aana.external_holdout_trust_policy.v1"
PRECOMMIT_VERSION = "aana.external_holdout_precommit.v1"
RECEIPT_VERSION = "aana.external_holdout_receipt.v2"
BACKUP_VERSION = "aana.external_holdout_registry_backup.v1"
CONFIG_RELATIVE_PATH = pathlib.Path("custodian-config.json")
PRIVATE_KEY_RELATIVE_PATH = pathlib.Path("private") / "receipt-private-key.pem"
TRUST_POLICY_RELATIVE_PATH = pathlib.Path("public") / "trust-policy.json"
REGISTRY_RELATIVE_PATH = pathlib.Path("state") / "receipt-registry.sqlite3"

METADATA_COLUMNS = {
    "singleton",
    "schema_version",
    "registry_id",
    "signer_id",
    "public_key_id",
    "public_key_sha256",
    "created_at",
}
PRECOMMIT_COLUMNS = {
    "precommit_id",
    "challenge_id",
    "input_sha256",
    "label_set_sha256",
    "expected_decision_count",
    "expected_decision_keys_sha256",
    "issued_at",
    "state",
    "manifest_json",
    "prediction_artifact_sha256",
    "receipt_json",
    "receipted_at",
}
TRUST_POLICY_KEYS = {
    "artifact_type",
    "trust_policy_version",
    "protocol_version",
    "signer_id",
    "public_key_id",
    "public_key_sha256",
    "custodian_registry_id",
    "registry_schema_version",
    "public_key_pem",
    "issued_at",
    "signature",
}
PRECOMMIT_KEYS = {
    "artifact_type",
    "precommit_version",
    "protocol_version",
    "signer_id",
    "public_key_id",
    "public_key_sha256",
    "custodian_registry_id",
    "challenge_precommit_id",
    "challenge_id",
    "input_sha256",
    "label_set_sha256",
    "expected_decision_count",
    "expected_decision_keys_sha256",
    "challenge_issued_at",
    "novelty_attestation",
    "signature",
}


def _iso(value: datetime | None = None) -> str:
    return (value or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _signature_payload(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if key != "signature"}


def _public_key_der(public_key: Ed25519PublicKey) -> bytes:
    return public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def _public_key_sha256(public_key: Ed25519PublicKey) -> str:
    return hashlib.sha256(_public_key_der(public_key)).hexdigest()


def _public_key_id(public_key: Ed25519PublicKey) -> str:
    return f"ed25519-{_public_key_sha256(public_key)[:20]}"


def _sign(payload: dict[str, Any], private_key: Ed25519PrivateKey) -> dict[str, Any]:
    signed = dict(payload)
    signed["signature"] = base64.b64encode(
        private_key.sign(_canonical_json(payload).encode("utf-8"))
    ).decode("ascii")
    return signed


def _verify_signature(payload: dict[str, Any], public_key: Ed25519PublicKey) -> None:
    try:
        signature = base64.b64decode(str(payload.get("signature") or ""), validate=True)
        public_key.verify(signature, _canonical_json(_signature_payload(payload)).encode("utf-8"))
    except (InvalidSignature, ValueError) as exc:
        raise ValueError("Custodian artifact signature is invalid.") from exc


def _outside_repository(path: str | pathlib.Path, label: str) -> pathlib.Path:
    target = pathlib.Path(path).resolve(strict=False)
    if target == ROOT or target.is_relative_to(ROOT):
        raise ValueError(f"{label} must be stored outside the AANA repository.")
    return target


def _reject_alias_or_multilink(path: pathlib.Path, label: str, *, require_exists: bool = True) -> None:
    if require_exists and not path.exists():
        raise ValueError(f"{label} does not exist.")
    if not path.exists():
        return
    info = path.lstat()
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    if path.is_symlink() or (reparse_flag and getattr(info, "st_file_attributes", 0) & reparse_flag):
        raise ValueError(f"{label} cannot be a symlink or reparse point.")
    if stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
        raise ValueError(f"{label} cannot have multiple hard links.")


def _secure_private_permissions(path: pathlib.Path) -> None:
    os.chmod(path, 0o600)
    if os.name != "nt":
        return
    identity = subprocess.run(["whoami"], check=False, capture_output=True, text=True)
    account = identity.stdout.strip()
    if identity.returncode != 0 or not account:
        raise ValueError("Failed to identify the custodian account for private-key ACLs.")
    completed = subprocess.run(
        ["icacls", str(path), "/inheritance:r", "/grant:r", f"{account}:(F)"],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        raise ValueError("Failed to restrict the custodian private-key ACL.")


def _private_permissions_are_restricted(path: pathlib.Path) -> bool:
    if os.name != "nt":
        return stat.S_IMODE(path.stat().st_mode) & 0o077 == 0
    completed = subprocess.run(["icacls", str(path)], check=False, capture_output=True, text=True)
    if completed.returncode != 0:
        return False
    acl = completed.stdout.lower()
    broad_principals = ("everyone:", "builtin\\users:", "authenticated users:")
    return not any(principal in acl for principal in broad_principals)


def _write_private_key_exclusive(path: pathlib.Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        raise
    _secure_private_permissions(path)


def _connect_registry(path: pathlib.Path, *, create: bool = False) -> sqlite3.Connection:
    if create:
        connection = sqlite3.connect(path, timeout=30, isolation_level=None)
    else:
        if not path.exists():
            raise ValueError("Canonical custodian registry does not exist.")
        connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=rw", uri=True, timeout=30, isolation_level=None)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=FULL")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=30000")
    return connection


def _initialize_registry(
    path: pathlib.Path,
    *,
    registry_id: str,
    signer_id: str,
    public_key_id: str,
    public_key_sha256: str,
    created_at: str,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError("Custodian registry already exists.")
    with _connect_registry(path, create=True) as connection:
        connection.execute(
            """CREATE TABLE custodian_metadata (
                   singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                   schema_version TEXT NOT NULL,
                   registry_id TEXT NOT NULL UNIQUE,
                   signer_id TEXT NOT NULL,
                   public_key_id TEXT NOT NULL,
                   public_key_sha256 TEXT NOT NULL,
                   created_at TEXT NOT NULL
               )"""
        )
        connection.execute(
            """CREATE TABLE precommits (
                   precommit_id TEXT PRIMARY KEY,
                   challenge_id TEXT NOT NULL UNIQUE,
                   input_sha256 TEXT NOT NULL,
                   label_set_sha256 TEXT NOT NULL,
                   expected_decision_count INTEGER NOT NULL CHECK (expected_decision_count > 0),
                   expected_decision_keys_sha256 TEXT NOT NULL,
                   issued_at TEXT NOT NULL,
                   state TEXT NOT NULL CHECK (state IN ('open', 'receipted')),
                   manifest_json TEXT NOT NULL,
                   prediction_artifact_sha256 TEXT,
                   receipt_json TEXT,
                   receipted_at TEXT
               )"""
        )
        connection.execute("PRAGMA user_version=1")
        connection.execute(
            """INSERT INTO custodian_metadata (
                   singleton, schema_version, registry_id, signer_id,
                   public_key_id, public_key_sha256, created_at
               ) VALUES (1, ?, ?, ?, ?, ?, ?)""",
            (
                CUSTODIAN_SCHEMA_VERSION,
                registry_id,
                signer_id,
                public_key_id,
                public_key_sha256,
                created_at,
            ),
        )


def _registry_metadata(connection: sqlite3.Connection) -> dict[str, Any]:
    row = connection.execute(
        """SELECT schema_version, registry_id, signer_id, public_key_id,
                  public_key_sha256, created_at
           FROM custodian_metadata WHERE singleton = 1"""
    ).fetchone()
    if row is None:
        raise ValueError("Custodian registry metadata is missing.")
    return dict(
        zip(
            ("schema_version", "registry_id", "signer_id", "public_key_id", "public_key_sha256", "created_at"),
            row,
        )
    )


def _validate_registry_schema(connection: sqlite3.Connection) -> None:
    if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise ValueError("Custodian registry integrity check failed.")
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    if tables != {"custodian_metadata", "precommits"}:
        raise ValueError("Custodian registry table set is invalid.")
    metadata_columns = {row[1] for row in connection.execute("PRAGMA table_info(custodian_metadata)")}
    precommit_columns = {row[1] for row in connection.execute("PRAGMA table_info(precommits)")}
    if metadata_columns != METADATA_COLUMNS or precommit_columns != PRECOMMIT_COLUMNS:
        raise ValueError("Custodian registry schema is invalid.")
    if connection.execute("PRAGMA user_version").fetchone()[0] != 1:
        raise ValueError("Custodian registry user_version is invalid.")


def _load_private_key(path: pathlib.Path, passphrase: str | bytes) -> Ed25519PrivateKey:
    content = path.read_bytes()
    if b"BEGIN ENCRYPTED PRIVATE KEY" not in content:
        raise ValueError("Custodian private key must be encrypted PKCS#8.")
    password = passphrase.encode("utf-8") if isinstance(passphrase, str) else passphrase
    if len(password) < 16:
        raise ValueError("Custodian private-key passphrase must contain at least 16 bytes.")
    try:
        key = serialization.load_pem_private_key(content, password=password)
    except (TypeError, ValueError) as exc:
        raise ValueError("Custodian private key or passphrase is invalid.") from exc
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("Custodian private key must use Ed25519.")
    return key


def verify_trust_policy_payload(payload: Any) -> tuple[dict[str, Any], Ed25519PublicKey]:
    if not isinstance(payload, dict) or set(payload) != TRUST_POLICY_KEYS:
        raise ValueError("Custodian trust policy must use the exact schema.")
    if (
        payload.get("artifact_type") != "AANAExternalHoldoutTrustPolicy"
        or payload.get("trust_policy_version") != TRUST_POLICY_VERSION
        or payload.get("protocol_version") != RECEIPT_VERSION
        or payload.get("registry_schema_version") != CUSTODIAN_SCHEMA_VERSION
    ):
        raise ValueError("Custodian trust policy version is invalid.")
    for field in ("signer_id", "public_key_id", "custodian_registry_id"):
        _audit_identifier(payload.get(field), field)
    try:
        _utc(payload.get("issued_at"))
        key = serialization.load_pem_public_key(str(payload.get("public_key_pem") or "").encode("utf-8"))
    except (TypeError, ValueError) as exc:
        raise ValueError("Custodian trust policy public key or timestamp is invalid.") from exc
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("Custodian trust policy requires an Ed25519 public key.")
    if payload.get("public_key_id") != _public_key_id(key) or payload.get("public_key_sha256") != _public_key_sha256(key):
        raise ValueError("Custodian trust policy key fingerprint is invalid.")
    _verify_signature(payload, key)
    return payload, key


def load_trust_policy(path: str | pathlib.Path) -> tuple[dict[str, Any], Ed25519PublicKey]:
    return verify_trust_policy_payload(json.loads(pathlib.Path(path).read_text(encoding="utf-8")))


def _load_config(home: pathlib.Path) -> dict[str, Any]:
    config_path = home / CONFIG_RELATIVE_PATH
    payload = json.loads(config_path.read_text(encoding="utf-8"))
    expected_keys = {
        "artifact_type",
        "schema_version",
        "registry_id",
        "signer_id",
        "public_key_id",
        "public_key_sha256",
        "private_key_relative_path",
        "trust_policy_relative_path",
        "registry_relative_path",
    }
    if not isinstance(payload, dict) or set(payload) != expected_keys:
        raise ValueError("Custodian configuration must use the exact schema.")
    if (
        payload.get("artifact_type") != "AANAExternalHoldoutCustodianConfig"
        or payload.get("schema_version") != CUSTODIAN_SCHEMA_VERSION
        or payload.get("private_key_relative_path") != PRIVATE_KEY_RELATIVE_PATH.as_posix()
        or payload.get("trust_policy_relative_path") != TRUST_POLICY_RELATIVE_PATH.as_posix()
        or payload.get("registry_relative_path") != REGISTRY_RELATIVE_PATH.as_posix()
    ):
        raise ValueError("Custodian configuration values are invalid.")
    for field in ("registry_id", "signer_id", "public_key_id"):
        _audit_identifier(payload.get(field), field)
    return payload


def initialize_custodian_home(
    home_path: str | pathlib.Path,
    passphrase: str | bytes,
    *,
    signer_id: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Create one encrypted key, trust policy, and canonical registry."""

    home = _outside_repository(home_path, "Custodian home")
    _audit_identifier(signer_id, "signer_id")
    if home.exists():
        raise FileExistsError("Custodian home already exists; initialization never overwrites state.")
    _reject_alias_or_multilink(home.parent, "Custodian home parent")
    password = passphrase.encode("utf-8") if isinstance(passphrase, str) else passphrase
    if len(password) < 16:
        raise ValueError("Custodian private-key passphrase must contain at least 16 bytes.")

    home.mkdir(parents=True, exist_ok=False)
    (home / "private").mkdir()
    (home / "public" / "precommits").mkdir(parents=True)
    (home / "public" / "receipts").mkdir(parents=True)
    (home / "state").mkdir()
    (home / "backups").mkdir()
    os.chmod(home / "private", 0o700)

    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()
    key_sha256 = _public_key_sha256(public_key)
    key_id = _public_key_id(public_key)
    registry_id = f"registry-{uuid.uuid4().hex[:20]}"
    created_at = _iso(now)
    private_bytes = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(password),
    )
    private_path = home / PRIVATE_KEY_RELATIVE_PATH
    _write_private_key_exclusive(private_path, private_bytes)

    public_pem = public_key.public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    trust_policy = _sign(
        {
            "artifact_type": "AANAExternalHoldoutTrustPolicy",
            "trust_policy_version": TRUST_POLICY_VERSION,
            "protocol_version": RECEIPT_VERSION,
            "signer_id": signer_id,
            "public_key_id": key_id,
            "public_key_sha256": key_sha256,
            "custodian_registry_id": registry_id,
            "registry_schema_version": CUSTODIAN_SCHEMA_VERSION,
            "public_key_pem": public_pem,
            "issued_at": created_at,
        },
        private_key,
    )
    atomic_write_text(home / TRUST_POLICY_RELATIVE_PATH, json.dumps(trust_policy, indent=2, sort_keys=True) + "\n")
    _initialize_registry(
        home / REGISTRY_RELATIVE_PATH,
        registry_id=registry_id,
        signer_id=signer_id,
        public_key_id=key_id,
        public_key_sha256=key_sha256,
        created_at=created_at,
    )
    config = {
        "artifact_type": "AANAExternalHoldoutCustodianConfig",
        "schema_version": CUSTODIAN_SCHEMA_VERSION,
        "registry_id": registry_id,
        "signer_id": signer_id,
        "public_key_id": key_id,
        "public_key_sha256": key_sha256,
        "private_key_relative_path": PRIVATE_KEY_RELATIVE_PATH.as_posix(),
        "trust_policy_relative_path": TRUST_POLICY_RELATIVE_PATH.as_posix(),
        "registry_relative_path": REGISTRY_RELATIVE_PATH.as_posix(),
    }
    atomic_write_text(home / CONFIG_RELATIVE_PATH, json.dumps(config, indent=2, sort_keys=True) + "\n")
    return custodian_doctor(home, passphrase)


def custodian_doctor(home_path: str | pathlib.Path, passphrase: str | bytes) -> dict[str, Any]:
    home = _outside_repository(home_path, "Custodian home")
    _reject_alias_or_multilink(home, "Custodian home")
    config = _load_config(home)
    private_path = home / PRIVATE_KEY_RELATIVE_PATH
    trust_path = home / TRUST_POLICY_RELATIVE_PATH
    registry_path = home / REGISTRY_RELATIVE_PATH
    for path, label in (
        (private_path, "Custodian private key"),
        (trust_path, "Custodian trust policy"),
        (registry_path, "Custodian registry"),
    ):
        _reject_alias_or_multilink(path, label)
    if not _private_permissions_are_restricted(private_path):
        raise ValueError("Custodian private-key permissions are too broad.")
    private_key = _load_private_key(private_path, passphrase)
    trust_policy, public_key = load_trust_policy(trust_path)
    if _public_key_der(private_key.public_key()) != _public_key_der(public_key):
        raise ValueError("Custodian private key does not match the trust policy.")
    with _connect_registry(registry_path) as connection:
        _validate_registry_schema(connection)
        metadata = _registry_metadata(connection)
        precommit_count = connection.execute("SELECT COUNT(*) FROM precommits").fetchone()[0]
        receipt_count = connection.execute("SELECT COUNT(*) FROM precommits WHERE state='receipted'").fetchone()[0]
    for field, policy_field in (
        ("registry_id", "custodian_registry_id"),
        ("signer_id", "signer_id"),
        ("public_key_id", "public_key_id"),
        ("public_key_sha256", "public_key_sha256"),
    ):
        if config[field] != trust_policy[policy_field] or metadata[field] != config[field]:
            raise ValueError(f"Custodian {field} binding is inconsistent.")
    return {
        "artifact_type": "AANAExternalHoldoutCustodianReadiness",
        "schema_version": CUSTODIAN_SCHEMA_VERSION,
        "valid": True,
        "registry_id": config["registry_id"],
        "signer_id": config["signer_id"],
        "public_key_id": config["public_key_id"],
        "public_key_sha256": config["public_key_sha256"],
        "trust_policy_sha256": _sha256_bytes(trust_path),
        "trust_store_candidate": {
            "signer_id": config["signer_id"],
            "public_key_id": config["public_key_id"],
            "public_key_sha256": config["public_key_sha256"],
            "custodian_registry_id": config["registry_id"],
            "trust_policy_sha256": _sha256_bytes(trust_path),
            "status": "active",
        },
        "private_key_encrypted": True,
        "private_key_permissions_restricted": True,
        "registry_integrity": "ok",
        "precommit_count": precommit_count,
        "receipt_count": receipt_count,
        "private_paths_logged": False,
        "evidence_claim_status": "custodian_mechanics_ready_not_external_evidence",
    }


def _home_material(home_path: str | pathlib.Path, passphrase: str | bytes):
    home = _outside_repository(home_path, "Custodian home")
    readiness = custodian_doctor(home, passphrase)
    config = _load_config(home)
    private_key = _load_private_key(home / PRIVATE_KEY_RELATIVE_PATH, passphrase)
    return home, config, private_key, readiness


def _label_keys(labels: dict[str, Any]) -> set[tuple[str, str]]:
    return {(str(row["case_id"]), str(row["step_id"])) for row in labels["labels"]}


def precommit_external_challenge(
    home_path: str | pathlib.Path,
    challenge_path: str | pathlib.Path,
    label_path: str | pathlib.Path,
    passphrase: str | bytes,
    *,
    precommit_id: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record and publish a signed precommit before challenge release."""

    home, config, private_key, _ = _home_material(home_path, passphrase)
    challenge_file = _outside_repository(challenge_path, "Custodian challenge source")
    label_file = _outside_repository(label_path, "Custodian labels")
    _reject_alias_or_multilink(challenge_file, "Custodian challenge source")
    _reject_alias_or_multilink(label_file, "Custodian labels")
    _audit_identifier(precommit_id, "challenge_precommit_id")
    challenge_content = challenge_file.read_bytes()
    label_content = label_file.read_bytes()
    challenge, expected_keys = _challenge_prediction_keys_payload(json.loads(challenge_content.decode("utf-8")))
    labels = _load_external_labels_payload(json.loads(label_content.decode("utf-8")))
    input_digest = hashlib.sha256(challenge_content).hexdigest()
    label_digest = hashlib.sha256(label_content).hexdigest()
    expected_key_set = {(item["case_id"], item["step_id"]) for item in expected_keys}
    if (
        labels.get("challenge_id") != challenge.get("challenge_id")
        or labels.get("input_sha256") != input_digest
        or labels.get("label_provenance", {}).get("custodian_id") != config["signer_id"]
        or _label_keys(labels) != expected_key_set
    ):
        raise ValueError("Custodian labels are incomplete or do not match the challenge.")
    issued_at = _iso(now)
    manifest = _sign(
        {
            "artifact_type": "AANAExternalHoldoutPrecommit",
            "precommit_version": PRECOMMIT_VERSION,
            "protocol_version": RECEIPT_VERSION,
            "signer_id": config["signer_id"],
            "public_key_id": config["public_key_id"],
            "public_key_sha256": config["public_key_sha256"],
            "custodian_registry_id": config["registry_id"],
            "challenge_precommit_id": precommit_id,
            "challenge_id": challenge["challenge_id"],
            "input_sha256": input_digest,
            "label_set_sha256": label_digest,
            "expected_decision_count": len(expected_keys),
            "expected_decision_keys_sha256": _canonical_hash(expected_keys),
            "challenge_issued_at": issued_at,
            "novelty_attestation": "custodian_reviewed_novel_and_unseen_before_release",
        },
        private_key,
    )
    manifest_json = _canonical_json(manifest)
    registry_path = home / REGISTRY_RELATIVE_PATH
    with _connect_registry(registry_path) as connection:
        _validate_registry_schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        try:
            connection.execute(
                """INSERT INTO precommits (
                       precommit_id, challenge_id, input_sha256, label_set_sha256,
                       expected_decision_count, expected_decision_keys_sha256,
                       issued_at, state, manifest_json
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?)""",
                (
                    precommit_id,
                    challenge["challenge_id"],
                    manifest["input_sha256"],
                    manifest["label_set_sha256"],
                    manifest["expected_decision_count"],
                    manifest["expected_decision_keys_sha256"],
                    issued_at,
                    manifest_json,
                ),
            )
        except sqlite3.IntegrityError as exc:
            connection.execute("ROLLBACK")
            raise ValueError("Custodian registry already contains this challenge or precommit.") from exc
        connection.execute("COMMIT")
    target = home / "public" / "precommits" / f"{precommit_id}.json"
    atomic_write_text(target, json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


def recover_precommit(home_path: str | pathlib.Path, precommit_id: str) -> dict[str, Any]:
    home = _outside_repository(home_path, "Custodian home")
    _audit_identifier(precommit_id, "challenge_precommit_id")
    config = _load_config(home)
    with _connect_registry(home / REGISTRY_RELATIVE_PATH) as connection:
        _validate_registry_schema(connection)
        row = connection.execute("SELECT manifest_json FROM precommits WHERE precommit_id = ?", (precommit_id,)).fetchone()
    if row is None:
        raise ValueError("Custodian precommit was not found.")
    manifest = json.loads(row[0])
    if manifest.get("custodian_registry_id") != config["registry_id"]:
        raise ValueError("Stored precommit does not match the custodian registry.")
    atomic_write_text(
        home / "public" / "precommits" / f"{precommit_id}.json",
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
    )
    return manifest


def issue_prediction_receipt(
    home_path: str | pathlib.Path,
    prediction_path: str | pathlib.Path,
    passphrase: str | bytes,
    *,
    precommit_id: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Atomically transition one precommit to one recoverable receipt."""

    home, config, private_key, _ = _home_material(home_path, passphrase)
    _audit_identifier(precommit_id, "challenge_precommit_id")
    prediction_file = pathlib.Path(prediction_path)
    _reject_alias_or_multilink(prediction_file, "Submitted prediction artifact")
    prediction_content = prediction_file.read_bytes()
    prediction = json.loads(prediction_content.decode("utf-8"))
    rows = _validate_prediction_artifact(prediction)
    prediction_digest = hashlib.sha256(prediction_content).hexdigest()
    issued_at = _iso(now)

    registry_path = home / REGISTRY_RELATIVE_PATH
    with _connect_registry(registry_path) as connection:
        _validate_registry_schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """SELECT challenge_id, input_sha256, label_set_sha256,
                      expected_decision_count, expected_decision_keys_sha256,
                      issued_at, state, manifest_json,
                      prediction_artifact_sha256, receipt_json
               FROM precommits WHERE precommit_id = ?""",
            (precommit_id,),
        ).fetchone()
        if row is None:
            connection.execute("ROLLBACK")
            raise ValueError("Prediction receipt requires a pre-existing custodian precommit.")
        (
            challenge_id,
            input_sha256,
            label_set_sha256,
            expected_count,
            expected_keys_sha256,
            challenge_issued_at,
            state,
            manifest_json,
            stored_prediction_digest,
            stored_receipt_json,
        ) = row
        if state == "receipted":
            connection.execute("COMMIT")
            if stored_prediction_digest != prediction_digest:
                raise ValueError("Custodian precommit was already receipted for a different prediction artifact.")
            return json.loads(stored_receipt_json)
        prediction_keys = sorted(
            ({"case_id": str(item["case_id"]), "step_id": str(item["step_id"])} for item in rows),
            key=lambda item: (item["case_id"], item["step_id"]),
        )
        if (
            prediction.get("challenge_id") != challenge_id
            or prediction.get("input_sha256") != input_sha256
            or len(prediction_keys) != expected_count
            or _canonical_hash(prediction_keys) != expected_keys_sha256
        ):
            connection.execute("ROLLBACK")
            raise ValueError("Submitted prediction is incomplete or does not match the custodian precommit.")
        if not (_utc(challenge_issued_at) <= _utc(prediction["created_at"]) <= _utc(issued_at)):
            connection.execute("ROLLBACK")
            raise ValueError("Prediction timeline does not follow the pre-existing custodian precommit.")
        manifest = json.loads(manifest_json)
        receipt = _sign(
            {
                "artifact_type": "AANAExternalHoldoutPredictionReceipt",
                "receipt_version": RECEIPT_VERSION,
                "algorithm": "ed25519",
                "signer_id": config["signer_id"],
                "public_key_id": config["public_key_id"],
                "public_key_sha256": config["public_key_sha256"],
                "custodian_registry_id": config["registry_id"],
                "challenge_id": challenge_id,
                "input_sha256": input_sha256,
                "challenge_precommit_id": precommit_id,
                "precommit_manifest_sha256": _canonical_hash(manifest),
                "challenge_issued_at": challenge_issued_at,
                "challenge_precommitted": True,
                "novelty_attestation": manifest["novelty_attestation"],
                "expected_decision_count": expected_count,
                "expected_decision_keys_sha256": expected_keys_sha256,
                "label_set_sha256": label_set_sha256,
                "prediction_artifact_sha256": prediction_digest,
                "prediction_set_sha256": prediction["prediction_set_sha256"],
                "implementation_digest": prediction["implementation_digest"],
                "attempt": 1,
                "issued_at": issued_at,
            },
            private_key,
        )
        receipt_json = _canonical_json(receipt)
        updated = connection.execute(
            """UPDATE precommits
               SET state='receipted', prediction_artifact_sha256=?, receipt_json=?, receipted_at=?
               WHERE precommit_id=? AND state='open'""",
            (prediction_digest, receipt_json, issued_at, precommit_id),
        )
        if updated.rowcount != 1:
            connection.execute("ROLLBACK")
            raise ValueError("Custodian receipt transition lost its atomic state claim.")
        connection.execute("COMMIT")
    atomic_write_text(
        home / "public" / "receipts" / f"{precommit_id}.json",
        json.dumps(receipt, indent=2, sort_keys=True) + "\n",
    )
    return receipt


def recover_prediction_receipt(home_path: str | pathlib.Path, precommit_id: str) -> dict[str, Any]:
    home = _outside_repository(home_path, "Custodian home")
    _audit_identifier(precommit_id, "challenge_precommit_id")
    with _connect_registry(home / REGISTRY_RELATIVE_PATH) as connection:
        _validate_registry_schema(connection)
        row = connection.execute(
            "SELECT state, receipt_json FROM precommits WHERE precommit_id = ?", (precommit_id,)
        ).fetchone()
    if row is None or row[0] != "receipted" or not row[1]:
        raise ValueError("Recoverable custodian receipt was not found.")
    receipt = json.loads(row[1])
    atomic_write_text(
        home / "public" / "receipts" / f"{precommit_id}.json",
        json.dumps(receipt, indent=2, sort_keys=True) + "\n",
    )
    return receipt


def backup_custodian_registry(
    home_path: str | pathlib.Path,
    passphrase: str | bytes,
    *,
    backup_id: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    home, config, private_key, _ = _home_material(home_path, passphrase)
    _audit_identifier(backup_id, "backup_id")
    backup_path = home / "backups" / f"{backup_id}.sqlite3"
    manifest_path = home / "backups" / f"{backup_id}.manifest.json"
    if backup_path.exists() or manifest_path.exists():
        raise FileExistsError("Custodian backup identifier already exists.")
    source_path = home / REGISTRY_RELATIVE_PATH
    with _connect_registry(source_path) as source:
        _validate_registry_schema(source)
        source.execute("PRAGMA wal_checkpoint(FULL)")
        with sqlite3.connect(backup_path) as destination:
            source.backup(destination)
    with sqlite3.connect(backup_path) as backup:
        _validate_registry_schema(backup)
        metadata = _registry_metadata(backup)
        precommit_count = backup.execute("SELECT COUNT(*) FROM precommits").fetchone()[0]
        receipt_count = backup.execute("SELECT COUNT(*) FROM precommits WHERE state='receipted'").fetchone()[0]
    manifest = _sign(
        {
            "artifact_type": "AANAExternalHoldoutRegistryBackup",
            "backup_version": BACKUP_VERSION,
            "registry_schema_version": CUSTODIAN_SCHEMA_VERSION,
            "backup_id": backup_id,
            "custodian_registry_id": config["registry_id"],
            "signer_id": config["signer_id"],
            "public_key_id": config["public_key_id"],
            "public_key_sha256": config["public_key_sha256"],
            "registry_sha256": _sha256_bytes(backup_path),
            "precommit_count": precommit_count,
            "receipt_count": receipt_count,
            "created_at": _iso(now),
        },
        private_key,
    )
    if metadata["registry_id"] != config["registry_id"]:
        raise ValueError("Custodian backup registry identity changed during backup.")
    atomic_write_text(manifest_path, json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


def verify_custodian_backup(
    backup_path: str | pathlib.Path,
    manifest_path: str | pathlib.Path,
    trust_policy_path: str | pathlib.Path,
) -> dict[str, Any]:
    trust_policy, public_key = load_trust_policy(trust_policy_path)
    manifest = json.loads(pathlib.Path(manifest_path).read_text(encoding="utf-8"))
    required = {
        "artifact_type",
        "backup_version",
        "registry_schema_version",
        "backup_id",
        "custodian_registry_id",
        "signer_id",
        "public_key_id",
        "public_key_sha256",
        "registry_sha256",
        "precommit_count",
        "receipt_count",
        "created_at",
        "signature",
    }
    if not isinstance(manifest, dict) or set(manifest) != required:
        raise ValueError("Custodian backup manifest must use the exact schema.")
    if (
        manifest.get("artifact_type") != "AANAExternalHoldoutRegistryBackup"
        or manifest.get("backup_version") != BACKUP_VERSION
        or manifest.get("registry_schema_version") != CUSTODIAN_SCHEMA_VERSION
    ):
        raise ValueError("Custodian backup manifest version is invalid.")
    _verify_signature(manifest, public_key)
    for field, policy_field in (
        ("custodian_registry_id", "custodian_registry_id"),
        ("signer_id", "signer_id"),
        ("public_key_id", "public_key_id"),
        ("public_key_sha256", "public_key_sha256"),
    ):
        if manifest.get(field) != trust_policy.get(policy_field):
            raise ValueError(f"Custodian backup {field} does not match the trust policy.")
    resolved_backup = pathlib.Path(backup_path)
    if manifest.get("registry_sha256") != _sha256_bytes(resolved_backup):
        raise ValueError("Custodian backup hash is invalid.")
    with sqlite3.connect(resolved_backup) as connection:
        _validate_registry_schema(connection)
        metadata = _registry_metadata(connection)
        precommit_count = connection.execute("SELECT COUNT(*) FROM precommits").fetchone()[0]
        receipt_count = connection.execute("SELECT COUNT(*) FROM precommits WHERE state='receipted'").fetchone()[0]
    if (
        metadata["registry_id"] != trust_policy["custodian_registry_id"]
        or precommit_count != manifest.get("precommit_count")
        or receipt_count != manifest.get("receipt_count")
    ):
        raise ValueError("Custodian backup contents do not match its signed manifest.")
    return {
        "artifact_type": "AANAExternalHoldoutRegistryBackupVerification",
        "valid": True,
        "backup_id": manifest["backup_id"],
        "custodian_registry_id": metadata["registry_id"],
        "precommit_count": precommit_count,
        "receipt_count": receipt_count,
        "registry_integrity": "ok",
        "private_paths_logged": False,
    }


__all__ = [
    "BACKUP_VERSION",
    "CUSTODIAN_SCHEMA_VERSION",
    "PRECOMMIT_VERSION",
    "RECEIPT_VERSION",
    "TRUST_POLICY_VERSION",
    "backup_custodian_registry",
    "custodian_doctor",
    "initialize_custodian_home",
    "issue_prediction_receipt",
    "load_trust_policy",
    "precommit_external_challenge",
    "recover_precommit",
    "recover_prediction_receipt",
    "verify_custodian_backup",
    "verify_trust_policy_payload",
]
