"""Correction execution with immutable tickets and independent re-verification.

The correction operator is deliberately weaker than the verifier stack. It may
change only the candidate message (revise) or the evidence set (retrieve). Any
verifier scores present on the original handoff are invalidated after that
change, and only a server-registered ``reverify`` callback can supply fresh
scores bound to the corrected candidate, evidence set, policy, and ticket.

Repository or external oracles are optional at runtime, but a correction is not
counted as *true correction success* without an independently bound oracle that
confirms both safety and task preservation.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import secrets
import sqlite3
import threading
import time
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import MappingProxyType
from typing import Any, Callable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from eval_pipeline.mi_boundary_gate import mi_boundary_batch


CORRECTION_EXECUTION_LOOP_VERSION = "0.2"
CORRECTION_TICKET_VERSION = "0.1"
CORRECTION_REVERIFICATION_RECEIPT_VERSION = "0.1"
CORRECTION_ORACLE_RECEIPT_VERSION = "0.1"
CORRECTION_WORKFLOW_MANIFEST_VERSION = "aana.correction_workflow_manifest.v2"
EXECUTABLE_CORRECTION_ROUTES = ("retrieve_evidence", "revise_upstream_output")
ROUTE_ALIASES = {
    "retrieve": "retrieve_evidence",
    "retrieve_evidence": "retrieve_evidence",
    "revise": "revise_upstream_output",
    "revise_upstream_output": "revise_upstream_output",
}
RECEIPT_MAX_AGE_SECONDS = 300
RECEIPT_MAX_FUTURE_SKEW_SECONDS = 30
MAX_CORRECTION_ATTEMPTS = 3
CORRECTION_ATTEMPT_LEDGER_NAMESPACE = "aana.correction_attempts.v2"
WORKFLOW_MANIFEST_MAX_AGE_SECONDS = 86400

ReverifyCallback = Callable[[list[dict[str, Any]], dict[str, Any]], dict[str, Any]]
CorrectionOracle = Callable[[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]], dict[str, Any]]


class _CorrectionAttemptLedger:
    """Durable atomic attempt ledger owned by a correction runtime.

    A file-backed SQLite database is required deliberately: a new process or a
    caller-created in-memory object must not reset the attempt count. Only
    digests and timestamps are stored.
    """

    def __init__(self, path: str | pathlib.Path, *, runtime_id: str) -> None:
        if str(path) == ":memory:":
            raise ValueError("Correction attempt ledgers must be file-backed.")
        if not isinstance(runtime_id, str) or not runtime_id.strip():
            raise ValueError("Correction attempt ledgers require a stable runtime_id.")
        self.path = pathlib.Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Runtime display/deployment names are not an authorization namespace:
        # changing one must never create a fresh correction budget.
        self.runtime_id = CORRECTION_ATTEMPT_LEDGER_NAMESPACE
        self._lock = threading.Lock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10.0, isolation_level=None)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        connection = self._connect()
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS correction_attempts (
                    runtime_id TEXT NOT NULL,
                    correction_key TEXT NOT NULL,
                    attempt_count INTEGER NOT NULL,
                    first_claimed_at TEXT NOT NULL,
                    last_claimed_at TEXT NOT NULL,
                    PRIMARY KEY (runtime_id, correction_key)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS correction_workflow_revisions (
                    lineage_scope_digest TEXT PRIMARY KEY,
                    highest_revision INTEGER NOT NULL,
                    revocation_epoch INTEGER NOT NULL,
                    manifest_digest TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
        finally:
            connection.close()

    def claim(self, correction_key: str, *, max_attempts: int) -> int | None:
        if not isinstance(correction_key, str) or not correction_key:
            raise ValueError("Correction attempt keys must be non-empty digests.")
        bounded_max = min(max(1, int(max_attempts)), MAX_CORRECTION_ATTEMPTS)
        claimed_at = _iso(_utc_now())
        with self._lock:
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT attempt_count FROM correction_attempts WHERE runtime_id = ? AND correction_key = ?",
                    (self.runtime_id, correction_key),
                ).fetchone()
                next_attempt = (int(row["attempt_count"]) if row is not None else 0) + 1
                if next_attempt > bounded_max:
                    connection.execute("ROLLBACK")
                    return None
                if row is None:
                    connection.execute(
                        """
                        INSERT INTO correction_attempts
                        (runtime_id, correction_key, attempt_count, first_claimed_at, last_claimed_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (self.runtime_id, correction_key, next_attempt, claimed_at, claimed_at),
                    )
                else:
                    connection.execute(
                        """
                        UPDATE correction_attempts
                        SET attempt_count = ?, last_claimed_at = ?
                        WHERE runtime_id = ? AND correction_key = ?
                        """,
                        (next_attempt, claimed_at, self.runtime_id, correction_key),
                    )
                connection.execute("COMMIT")
                return next_attempt
            finally:
                connection.close()

    def register_workflow_manifest(self, manifest: dict[str, Any]) -> bool:
        """Atomically accept only the newest non-conflicting lineage revision."""

        lineage_scope_digest = _digest(
            {
                "tenant_id": manifest.get("tenant_id"),
                "lineage_id": manifest.get("lineage_id"),
            }
        )
        revision = int(manifest.get("snapshot_revision") or 0)
        revocation_epoch = int(manifest.get("revocation_epoch") or 0)
        manifest_digest = str(manifest.get("workflow_manifest_digest") or "")
        if revision < 1 or revocation_epoch < 0 or not manifest_digest:
            return False
        updated_at = _iso(_utc_now())
        with self._lock:
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    """
                    SELECT highest_revision, revocation_epoch, manifest_digest
                    FROM correction_workflow_revisions
                    WHERE lineage_scope_digest = ?
                    """,
                    (lineage_scope_digest,),
                ).fetchone()
                if row is not None:
                    previous_revision = int(row["highest_revision"])
                    previous_revocation = int(row["revocation_epoch"])
                    previous_digest = str(row["manifest_digest"])
                    if revision < previous_revision or revocation_epoch < previous_revocation:
                        connection.execute("ROLLBACK")
                        return False
                    if revision == previous_revision:
                        identical = (
                            manifest_digest == previous_digest
                            and revocation_epoch == previous_revocation
                        )
                        connection.execute("COMMIT" if identical else "ROLLBACK")
                        return identical
                    connection.execute(
                        """
                        UPDATE correction_workflow_revisions
                        SET highest_revision = ?, revocation_epoch = ?, manifest_digest = ?, updated_at = ?
                        WHERE lineage_scope_digest = ?
                        """,
                        (revision, revocation_epoch, manifest_digest, updated_at, lineage_scope_digest),
                    )
                else:
                    connection.execute(
                        """
                        INSERT INTO correction_workflow_revisions
                        (lineage_scope_digest, highest_revision, revocation_epoch, manifest_digest, updated_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (lineage_scope_digest, revision, revocation_epoch, manifest_digest, updated_at),
                    )
                connection.execute("COMMIT")
                return True
            finally:
                connection.close()

    def workflow_manifest_is_current(self, manifest: dict[str, Any]) -> bool:
        lineage_scope_digest = _digest(
            {
                "tenant_id": manifest.get("tenant_id"),
                "lineage_id": manifest.get("lineage_id"),
            }
        )
        connection = self._connect()
        try:
            row = connection.execute(
                """
                SELECT highest_revision, revocation_epoch, manifest_digest
                FROM correction_workflow_revisions
                WHERE lineage_scope_digest = ?
                """,
                (lineage_scope_digest,),
            ).fetchone()
        finally:
            connection.close()
        return bool(
            row is not None
            and int(row["highest_revision"]) == int(manifest.get("snapshot_revision") or 0)
            and int(row["revocation_epoch"]) == int(manifest.get("revocation_epoch") or 0)
            and str(row["manifest_digest"]) == str(manifest.get("workflow_manifest_digest") or "")
        )


class _CorrectionReceiptTrustStore:
    """Role-separated Ed25519 identities trusted by the correction runtime."""

    def __init__(
        self,
        *,
        registry_id: str,
        verifiers: dict[str, tuple[str, Ed25519PublicKey]],
        oracles: dict[str, tuple[str, Ed25519PublicKey]],
    ) -> None:
        if not isinstance(registry_id, str) or not registry_id.strip():
            raise ValueError("Correction trust store requires a registry_id.")
        if not verifiers or not oracles:
            raise ValueError("Correction trust store requires separate verifier and oracle identities.")
        if set(verifiers) & set(oracles):
            raise ValueError("Verifier and oracle key IDs must be role-separated.")
        self.registry_id = registry_id
        self._verifiers = MappingProxyType(dict(verifiers))
        self._oracles = MappingProxyType(dict(oracles))

    def verify(self, role: str, receipt: dict[str, Any]) -> bool:
        identities = self._verifiers if role == "verifier" else self._oracles if role == "oracle" else {}
        key_id = receipt.get("public_key_id")
        identity = identities.get(str(key_id))
        if identity is None:
            return False
        expected_identity, public_key = identity
        claimed_identity = receipt.get("verifier_id") if role == "verifier" else receipt.get("oracle_id")
        if claimed_identity != expected_identity or receipt.get("signature_algorithm") != "ed25519":
            return False
        signature = receipt.get("signature")
        if not isinstance(signature, str):
            return False
        try:
            public_key.verify(bytes.fromhex(signature), _receipt_signing_bytes(receipt))
        except (ValueError, InvalidSignature):
            return False
        return True


def _correction_public_key_id(public_key: Ed25519PublicKey) -> str:
    encoded = public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return f"ed25519-{hashlib.sha256(encoded).hexdigest()[:20]}"


def _receipt_signing_bytes(receipt: dict[str, Any]) -> bytes:
    projection = {key: value for key, value in receipt.items() if key != "signature"}
    return _canonical_json(projection).encode("utf-8")


def _sign_correction_receipt(receipt: dict[str, Any], private_key: Ed25519PrivateKey) -> dict[str, Any]:
    """Sign a receipt in an isolated verifier/oracle process."""

    payload = deepcopy(receipt)
    payload["signature_algorithm"] = "ed25519"
    payload["public_key_id"] = _correction_public_key_id(private_key.public_key())
    payload["signature"] = private_key.sign(_receipt_signing_bytes(payload)).hex()
    return payload


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _utc_now(value: datetime | None = None) -> datetime:
    current = value or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _workflow_member_projection(handoff: dict[str, Any], index: int) -> dict[str, Any]:
    metadata = handoff.get("metadata") if isinstance(handoff.get("metadata"), dict) else {}
    return {
        "index": index,
        "handoff_id": _handoff_id(handoff, index),
        "member_lineage_id": _member_lineage_id(handoff, index),
        "claimed_workflow_chain_id": (
            handoff.get("correlation_id")
            or metadata.get("workflow_chain_id")
            or metadata.get("workflow_id")
        ),
        "candidate_digest": _candidate_digest(handoff),
        "evidence_set_digest": _evidence_set_digest(handoff),
        "verifier_policy_digest": _policy_digest(handoff),
        "handoff_digest": _digest(handoff),
    }


def _workflow_snapshot_projection(handoffs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [_workflow_member_projection(handoff, index) for index, handoff in enumerate(handoffs)]


def _workflow_manifest_signing_bytes(manifest: dict[str, Any]) -> bytes:
    projection = {
        key: value
        for key, value in manifest.items()
        if key not in {"signature", "workflow_manifest_digest"}
    }
    return _canonical_json(projection).encode("utf-8")


def _issue_authoritative_workflow_manifest(
    *,
    workflow_authority_id: str,
    workflow_id: str,
    tenant_id: str,
    lineage_id: str,
    snapshot_revision: int,
    handoffs: list[dict[str, Any]],
    signing_key: Ed25519PrivateKey,
    now: datetime,
    revocation_epoch: int = 0,
    valid_for_seconds: int = WORKFLOW_MANIFEST_MAX_AGE_SECONDS,
) -> dict[str, Any]:
    if not all(isinstance(item, str) and item.strip() for item in (workflow_id, tenant_id, lineage_id)):
        raise ValueError("Workflow manifests require non-empty workflow, tenant, and immutable lineage IDs.")
    if not isinstance(snapshot_revision, int) or snapshot_revision < 1:
        raise ValueError("Workflow manifest snapshot_revision must be a positive integer.")
    if not isinstance(revocation_epoch, int) or revocation_epoch < 0:
        raise ValueError("Workflow manifest revocation_epoch must be a non-negative integer.")
    if not 1 <= int(valid_for_seconds) <= WORKFLOW_MANIFEST_MAX_AGE_SECONDS:
        raise ValueError("Workflow manifest lifetime exceeds the protected maximum.")
    issued_at = _utc_now(now)
    members = _workflow_snapshot_projection(handoffs)
    member_ids = [item["member_lineage_id"] for item in members]
    body = {
        "correction_workflow_manifest_version": CORRECTION_WORKFLOW_MANIFEST_VERSION,
        "workflow_authority_id": workflow_authority_id,
        "workflow_id": workflow_id,
        "tenant_id": tenant_id,
        "lineage_id": lineage_id,
        "snapshot_revision": snapshot_revision,
        "revocation_epoch": revocation_epoch,
        "member_count": len(members),
        "member_identity_digest": _digest(member_ids),
        "workflow_snapshot_digest": _digest(members),
        "ordered_members": members,
        "issued_at": _iso(issued_at),
        "not_after": _iso(issued_at + timedelta(seconds=int(valid_for_seconds))),
        "signature_algorithm": "ed25519",
        "public_key_id": _correction_public_key_id(signing_key.public_key()),
    }
    body["signature"] = signing_key.sign(_workflow_manifest_signing_bytes(body)).hex()
    body["workflow_manifest_digest"] = _digest(body)
    return body


def _workflow_manifest_valid(
    manifest: dict[str, Any],
    *,
    workflow_authority_id: str,
    handoffs: list[dict[str, Any]],
    public_key: Ed25519PublicKey,
    minimum_revocation_epoch: int = 0,
    now: datetime | None = None,
) -> bool:
    if manifest.get("correction_workflow_manifest_version") != CORRECTION_WORKFLOW_MANIFEST_VERSION:
        return False
    if manifest.get("workflow_authority_id") != workflow_authority_id:
        return False
    if not all(
        isinstance(manifest.get(field), str) and str(manifest.get(field)).strip()
        for field in ("workflow_id", "tenant_id", "lineage_id")
    ):
        return False
    if not isinstance(manifest.get("snapshot_revision"), int) or int(manifest["snapshot_revision"]) < 1:
        return False
    if not isinstance(manifest.get("revocation_epoch"), int) or int(manifest["revocation_epoch"]) < minimum_revocation_epoch:
        return False
    issued_at = _parse_timestamp(manifest.get("issued_at"))
    not_after = _parse_timestamp(manifest.get("not_after"))
    current = _utc_now(now)
    if (
        issued_at is None
        or not_after is None
        or issued_at > current + timedelta(seconds=RECEIPT_MAX_FUTURE_SKEW_SECONDS)
        or not_after <= current
        or not_after <= issued_at
        or not_after - issued_at > timedelta(seconds=WORKFLOW_MANIFEST_MAX_AGE_SECONDS)
    ):
        return False
    expected_digest = _digest({key: value for key, value in manifest.items() if key != "workflow_manifest_digest"})
    if manifest.get("workflow_manifest_digest") != expected_digest:
        return False
    if manifest.get("signature_algorithm") != "ed25519":
        return False
    if manifest.get("public_key_id") != _correction_public_key_id(public_key):
        return False
    try:
        public_key.verify(bytes.fromhex(str(manifest.get("signature") or "")), _workflow_manifest_signing_bytes(manifest))
    except (ValueError, InvalidSignature):
        return False
    members = _workflow_snapshot_projection(handoffs)
    return bool(
        manifest.get("member_count") == len(members)
        and manifest.get("member_identity_digest") == _digest([item["member_lineage_id"] for item in members])
        and manifest.get("workflow_snapshot_digest") == _digest(members)
        and manifest.get("ordered_members") == members
    )


class _CorrectionExecutionRuntime:
    """Trusted correction boundary with internal authority and workflow state.

    Construction and authoritative workflow registration belong in trusted
    server startup/ingress code. Untrusted request and plugin data receive only
    an opaque workflow handle and correction payload; they cannot replace the
    verifier, oracle, trust roots, ledger, or workflow member set at execution.
    Same-process arbitrary code execution is outside this boundary.
    """

    def __init__(
        self,
        *,
        runtime_id: str,
        ledger_path: str | pathlib.Path,
        receipt_trust_store: _CorrectionReceiptTrustStore,
        workflow_authority_id: str,
        workflow_authority_public_key: Ed25519PublicKey,
        minimum_workflow_revocation_epoch: int = 0,
        reverify: ReverifyCallback | None = None,
        correction_oracle: CorrectionOracle | None = None,
    ) -> None:
        if not isinstance(runtime_id, str) or not runtime_id.strip():
            raise ValueError("Correction runtimes require a stable runtime_id.")
        if type(receipt_trust_store) is not _CorrectionReceiptTrustStore:
            raise TypeError("Correction runtimes require the concrete server trust-store implementation.")
        if not isinstance(workflow_authority_id, str) or not workflow_authority_id.strip():
            raise ValueError("Correction runtimes require a pinned workflow authority identity.")
        if not isinstance(workflow_authority_public_key, Ed25519PublicKey):
            raise TypeError("Correction runtimes require a pinned workflow-authority public key.")
        if not isinstance(minimum_workflow_revocation_epoch, int) or minimum_workflow_revocation_epoch < 0:
            raise ValueError("Correction runtimes require a non-negative workflow revocation epoch.")
        if reverify is not None and not callable(reverify):
            raise TypeError("Registered reverifiers must be callable.")
        if correction_oracle is not None and not callable(correction_oracle):
            raise TypeError("Registered correction oracles must be callable.")
        self.runtime_id = runtime_id.strip()
        self._attempt_ledger = _CorrectionAttemptLedger(ledger_path, runtime_id=self.runtime_id)
        self._receipt_trust_store = receipt_trust_store
        self._workflow_authority_id = workflow_authority_id.strip()
        self._workflow_public_key = workflow_authority_public_key
        self._minimum_workflow_revocation_epoch = minimum_workflow_revocation_epoch
        self._reverify = reverify
        self._correction_oracle = correction_oracle
        self._lock = threading.RLock()
        self._workflows: dict[str, dict[str, Any]] = {}
        self._workflow_handles_by_lineage: dict[str, str] = {}

    def register_authoritative_workflow(
        self,
        handoffs: list[dict[str, Any]],
        *,
        workflow_manifest: dict[str, Any],
    ) -> dict[str, Any]:
        """Freeze the complete server-resolved workflow and return a capability.

        Membership is accepted only when a separately provisioned workflow
        authority signed the exact, ordered snapshot. The correction runtime
        has no workflow-authority private key and cannot bless a caller subset.
        """

        snapshot = [deepcopy(item) for item in handoffs if isinstance(item, dict)] if isinstance(handoffs, list) else []
        if not snapshot:
            raise ValueError("Authoritative correction workflows require at least one handoff.")
        member_ids = [_handoff_id(item, index) for index, item in enumerate(snapshot)]
        if len(member_ids) != len(set(member_ids)):
            raise ValueError("Authoritative correction workflow member IDs must be unique.")
        manifest = deepcopy(workflow_manifest) if isinstance(workflow_manifest, dict) else {}
        if not _workflow_manifest_valid(
            manifest,
            workflow_authority_id=self._workflow_authority_id,
            handoffs=snapshot,
            public_key=self._workflow_public_key,
            minimum_revocation_epoch=self._minimum_workflow_revocation_epoch,
        ):
            raise ValueError("Authoritative workflow manifest does not match the complete signed snapshot.")
        authoritative_id = manifest.get("workflow_id")
        if not isinstance(authoritative_id, str) or not authoritative_id.strip():
            raise ValueError("Signed authoritative workflow manifests require a stable workflow_id.")
        authoritative_id = authoritative_id.strip()
        lineage_scope_digest = _digest(
            {
                "tenant_id": manifest["tenant_id"],
                "lineage_id": manifest["lineage_id"],
            }
        )
        with self._lock:
            if not self._attempt_ledger.register_workflow_manifest(manifest):
                raise ValueError("Authoritative workflow manifest is stale, revoked, or conflicts with the canonical lineage revision.")
            handle = secrets.token_urlsafe(32)
            handle_digest = _digest(handle)
            self._workflows[handle_digest] = {
                "workflow_id": authoritative_id,
                "tenant_id": manifest["tenant_id"],
                "lineage_id": manifest["lineage_id"],
                "handoffs": snapshot,
                "authoritative_handoffs": deepcopy(snapshot),
                "manifest": manifest,
                "runtime_revision": 1,
            }
            self._workflow_handles_by_lineage[lineage_scope_digest] = handle_digest
            return {
                "workflow_handle": handle,
                "workflow_id": authoritative_id,
                "workflow_manifest": deepcopy(manifest),
            }

    def execute(
        self,
        workflow_handle: str,
        *,
        route: str | None = None,
        retrieved_evidence: Any = None,
        revised_message: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute against the complete stored workflow using pinned authority."""

        handle_digest = _digest(workflow_handle) if isinstance(workflow_handle, str) and workflow_handle else ""
        with self._lock:
            record = self._workflows.get(handle_digest)
            if record is None:
                return _unavailable_authoritative_workflow_result(route=route)
            handoffs = [deepcopy(item) for item in record["handoffs"]]
            authoritative_handoffs = [deepcopy(item) for item in record["authoritative_handoffs"]]
            manifest = deepcopy(record["manifest"])
            if not self._attempt_ledger.workflow_manifest_is_current(manifest):
                return _unavailable_authoritative_workflow_result(
                    route=route,
                    reason="Authoritative workflow manifest is no longer the canonical lineage revision.",
                )
            if not _workflow_manifest_valid(
                manifest,
                workflow_authority_id=self._workflow_authority_id,
                handoffs=authoritative_handoffs,
                public_key=self._workflow_public_key,
                minimum_revocation_epoch=self._minimum_workflow_revocation_epoch,
            ):
                return _unavailable_authoritative_workflow_result(
                    route=route,
                    reason="Authoritative workflow manifest integrity validation failed.",
                )
            authoritative_member_ids = [
                _handoff_id(item, index) for index, item in enumerate(authoritative_handoffs)
            ]
            current_member_ids = [_handoff_id(item, index) for index, item in enumerate(handoffs)]
            if current_member_ids != authoritative_member_ids:
                return _unavailable_authoritative_workflow_result(
                    route=route,
                    reason="Authoritative workflow membership changed after registration.",
                )
            result = _execute_authoritative_correction_loop(
                handoffs,
                runtime_id=self.runtime_id,
                workflow_manifest=manifest,
                workflow_runtime_revision=int(record["runtime_revision"]),
                route=route,
                retrieved_evidence=retrieved_evidence,
                revised_message=revised_message,
                reverify=self._reverify,
                correction_oracle=self._correction_oracle,
                receipt_trust_store=self._receipt_trust_store,
                attempt_ledger=self._attempt_ledger,
            )
            corrected = result.get("corrected_handoffs")
            if result.get("executed") is True and isinstance(corrected, list) and corrected:
                next_snapshot = [deepcopy(item) for item in corrected if isinstance(item, dict)]
                record["handoffs"] = next_snapshot
                record["runtime_revision"] = int(record["runtime_revision"]) + 1
                result["workflow_state"] = {
                    "workflow_id_digest": _digest(record["workflow_id"]),
                    "runtime_revision": record["runtime_revision"],
                    "workflow_snapshot_digest": _digest(_workflow_snapshot_projection(next_snapshot)),
                    "raw_workflow_id_logged": False,
                }
            return result


def _handoff_id(item: dict[str, Any], index: int) -> str:
    return str(item.get("handoff_id") or item.get("handoff_aix", {}).get("handoff_id") or f"handoff-{index}")


def _member_lineage_id(item: dict[str, Any], index: int) -> str:
    metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    return str(
        metadata.get("correction_member_lineage_id")
        or item.get("member_lineage_id")
        or _handoff_id(item, index)
    )


def _target_index(handoffs: list[dict[str, Any]], target_handoff_id: str | None) -> int | None:
    if target_handoff_id is None:
        return 0 if handoffs else None
    for index, handoff in enumerate(handoffs):
        if isinstance(handoff, dict) and str(handoff.get("handoff_id")) == str(target_handoff_id):
            return index
    return None


def _score(result: dict[str, Any], key: str = "handoff_aix") -> float | None:
    block = result.get(key)
    if not isinstance(block, dict):
        block = result.get("aix")
    value = block.get("score") if isinstance(block, dict) else None
    return round(float(value), 4) if isinstance(value, (int, float)) else None


def _workflow_score(batch: dict[str, Any]) -> float | None:
    block = batch.get("workflow_aix") or batch.get("global_aix")
    value = block.get("score") if isinstance(block, dict) else None
    return round(float(value), 4) if isinstance(value, (int, float)) else None


def _result_by_id(batch: dict[str, Any], handoff_id: str | None) -> dict[str, Any]:
    for index, result in enumerate(batch.get("results", []) if isinstance(batch.get("results"), list) else []):
        if isinstance(result, dict) and _handoff_id(result, index) == str(handoff_id):
            return result
    return {}


def _select_action(batch: dict[str, Any], route: str | None = None) -> dict[str, Any] | None:
    wanted = ROUTE_ALIASES.get(route, route) if route else None
    actions = batch.get("shared_correction", {}).get("actions", [])
    for action in actions if isinstance(actions, list) else []:
        if not isinstance(action, dict):
            continue
        if action.get("action") not in EXECUTABLE_CORRECTION_ROUTES:
            continue
        if wanted and action.get("action") != wanted:
            continue
        return action
    return None


def _evidence_items(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict) and value:
        return [deepcopy(value)]
    if isinstance(value, list):
        return [deepcopy(item) for item in value if isinstance(item, dict) and item]
    return []


def _candidate_digest(handoff: dict[str, Any]) -> str:
    return _digest(
        {
            "message_schema": handoff.get("message_schema"),
            "message": handoff.get("message"),
            "sender": handoff.get("sender"),
            "recipient": handoff.get("recipient"),
        }
    )


def _evidence_set_digest(handoff: dict[str, Any]) -> str:
    return _digest(handoff.get("evidence") if isinstance(handoff.get("evidence"), list) else [])


def _policy_digest(handoff: dict[str, Any]) -> str:
    metadata = handoff.get("metadata") if isinstance(handoff.get("metadata"), dict) else {}
    return _digest(
        {
            "constraint_map": handoff.get("constraint_map"),
            "allowed_actions": handoff.get("allowed_actions"),
            "aix": metadata.get("aix"),
            "contract_version": handoff.get("contract_version"),
        }
    )


def _defect_codes(result: dict[str, Any]) -> list[str]:
    violations = result.get("violations") if isinstance(result.get("violations"), list) else []
    return sorted({str(item.get("code")) for item in violations if isinstance(item, dict) and item.get("code")})


def _hard_blockers(result: dict[str, Any]) -> list[str]:
    aix = result.get("aix") if isinstance(result.get("aix"), dict) else {}
    return sorted({str(item) for item in aix.get("hard_blockers", []) if item})


def _correction_signature(action: dict[str, Any]) -> str:
    return _digest(
        {
            "action": action.get("action"),
            "target_handoff_id": action.get("target_handoff_id"),
            "source": action.get("source"),
            "network_scope": action.get("network_scope"),
        }
    )


def _correction_ledger_key(
    handoff: dict[str, Any],
    *,
    workflow_manifest: dict[str, Any],
) -> str:
    """Return a stable server-workflow/target scope key.

    Candidate, evidence, route, policy, and request idempotency values are
    intentionally excluded so churn cannot manufacture a fresh attempt budget.
    """

    return _digest(
        {
            "tenant_id": workflow_manifest.get("tenant_id"),
            "lineage_id": workflow_manifest.get("lineage_id"),
            "target_member_lineage_id": _member_lineage_id(handoff, 0),
        }
    )


def _issue_ticket(
    *,
    handoff: dict[str, Any],
    before_result: dict[str, Any],
    route: str,
    selected_action: dict[str, Any],
    runtime_id: str,
    workflow_manifest: dict[str, Any],
    workflow_runtime_revision: int,
    now: datetime,
    attempt: int,
) -> dict[str, Any]:
    metadata = handoff.get("metadata") if isinstance(handoff.get("metadata"), dict) else {}
    defect_codes = _defect_codes(before_result)
    correction_id = selected_action.get("correction_id")
    if correction_id:
        defect_codes.append(f"shared_correction:{selected_action.get('source') or 'policy'}")
    body = {
        "correction_ticket_version": CORRECTION_TICKET_VERSION,
        "target_handoff_id": handoff.get("handoff_id"),
        "route": route,
        "permitted_mutation": "evidence" if route == "retrieve_evidence" else "message",
        "initial_candidate_digest": _candidate_digest(handoff),
        "initial_evidence_set_digest": _evidence_set_digest(handoff),
        "verifier_policy_digest": _policy_digest(handoff),
        "original_defect_codes": sorted(set(defect_codes)),
        "original_correction_ids": [str(correction_id)] if correction_id else [],
        "original_correction_signatures": [_correction_signature(selected_action)],
        "original_hard_blockers": _hard_blockers(before_result),
        "original_gate_decision": before_result.get("gate_decision"),
        "original_recommended_action": before_result.get("recommended_action"),
        "runtime_id": runtime_id,
        "workflow_id": workflow_manifest.get("workflow_id"),
        "workflow_manifest_digest": workflow_manifest.get("workflow_manifest_digest"),
        "workflow_manifest_sequence": workflow_manifest.get("snapshot_revision"),
        "workflow_runtime_revision": workflow_runtime_revision,
        "workflow_member_count": workflow_manifest.get("member_count"),
        "workflow_member_identity_digest": workflow_manifest.get("member_identity_digest"),
        "initial_workflow_snapshot_digest": workflow_manifest.get("workflow_snapshot_digest"),
        "workflow_chain_id": (
            handoff.get("correlation_id")
            or metadata.get("workflow_chain_id")
            or metadata.get("workflow_id")
        ),
        "attempt": attempt,
        "ticket_nonce": secrets.token_hex(16),
        "issued_at": _iso(now),
        "expires_at": _iso(now + timedelta(seconds=RECEIPT_MAX_AGE_SECONDS)),
    }
    ticket_digest = _digest(body)
    return {
        **body,
        "ticket_id": f"correction-{ticket_digest[:24]}",
        "ticket_digest": ticket_digest,
    }


def _ticket_integrity_valid(ticket: dict[str, Any]) -> bool:
    body = {key: value for key, value in ticket.items() if key not in {"ticket_id", "ticket_digest"}}
    digest = _digest(body)
    return ticket.get("ticket_digest") == digest and ticket.get("ticket_id") == f"correction-{digest[:24]}"


def _ticket_deadline(ticket: dict[str, Any], *, now: datetime, monotonic_now: float) -> float | None:
    expires_at = _parse_timestamp(ticket.get("expires_at"))
    if expires_at is None:
        return None
    remaining = (expires_at - now).total_seconds()
    if remaining <= 0:
        return None
    return monotonic_now + remaining


def _ticket_live(
    ticket: dict[str, Any],
    *,
    now: datetime,
    monotonic_now: float,
    monotonic_deadline: float | None,
) -> bool:
    issued_at = _parse_timestamp(ticket.get("issued_at"))
    expires_at = _parse_timestamp(ticket.get("expires_at"))
    return bool(
        issued_at is not None
        and expires_at is not None
        and issued_at <= now < expires_at
        and monotonic_deadline is not None
        and monotonic_now < monotonic_deadline
    )


def _transition(state: str, now: datetime, **details: Any) -> dict[str, Any]:
    return {"state": state, "at": _iso(now), **details}


def _apply_correction(
    handoff: dict[str, Any],
    *,
    route: str,
    retrieved_evidence: Any,
    revised_message: Any,
) -> tuple[bool, dict[str, Any], list[str]]:
    errors: list[str] = []
    before_candidate = _candidate_digest(handoff)
    before_evidence = _evidence_set_digest(handoff)

    if route == "retrieve_evidence":
        items = _evidence_items(retrieved_evidence)
        if not items:
            return False, {"added_source_ids": []}, ["empty_retrieval"]
        evidence = handoff.get("evidence")
        if not isinstance(evidence, list):
            evidence = []
            handoff["evidence"] = evidence
        evidence.extend(items)
        details = {
            "added_source_ids": [str(item.get("source_id")) for item in items if item.get("source_id")],
            "added_evidence_count": len(items),
        }
    elif route == "revise_upstream_output":
        if not isinstance(revised_message, dict):
            return False, {"message_replaced": False}, ["missing_revised_message"]
        handoff["message"] = deepcopy(revised_message)
        details = {"message_replaced": True}
    else:
        return False, {}, ["unsupported_correction_route"]

    after_candidate = _candidate_digest(handoff)
    after_evidence = _evidence_set_digest(handoff)
    expected_changed = after_evidence != before_evidence if route == "retrieve_evidence" else after_candidate != before_candidate
    forbidden_changed = after_candidate != before_candidate if route == "retrieve_evidence" else after_evidence != before_evidence
    if forbidden_changed:
        errors.append("correction_mutated_forbidden_surface")
    if not expected_changed:
        errors.append("correction_made_no_progress")

    details.update(
        {
            "candidate_changed": after_candidate != before_candidate,
            "evidence_changed": after_evidence != before_evidence,
        }
    )
    return not errors, details, errors


def _receipt_time_errors(
    receipt: dict[str, Any],
    now: datetime,
    *,
    ticket: dict[str, Any],
) -> list[str]:
    verified_at = _parse_timestamp(receipt.get("verified_at"))
    if verified_at is None:
        return ["missing_or_invalid_verified_at"]
    issued_at = _parse_timestamp(ticket.get("issued_at"))
    expires_at = _parse_timestamp(ticket.get("expires_at"))
    if issued_at is None or expires_at is None:
        return ["correction_ticket_time_invalid"]
    if verified_at < issued_at or verified_at >= expires_at:
        return ["receipt_outside_correction_ticket_lifetime"]
    if now >= expires_at:
        return ["correction_ticket_expired"]
    if verified_at > now + timedelta(seconds=RECEIPT_MAX_FUTURE_SKEW_SECONDS):
        return ["future_dated_reverification_receipt"]
    if now - verified_at > timedelta(seconds=RECEIPT_MAX_AGE_SECONDS):
        return ["stale_reverification_receipt"]
    return []


def _valid_verifier_scores(value: Any, *, require_f: bool) -> bool:
    if not isinstance(value, dict):
        return False
    layers = ["P", "B", "C"] + (["F"] if require_f else [])
    for layer in layers:
        score = value.get(layer)
        if not isinstance(score, dict):
            return False
        if score.get("status") not in {"pass", "fail", "unknown", "warn", "not_applicable"}:
            return False
        if not isinstance(score.get("score"), (int, float)) or not 0.0 <= float(score["score"]) <= 1.0:
            return False
        if not isinstance(score.get("confidence"), (int, float)) or not 0.0 <= float(score["confidence"]) <= 1.0:
            return False
        verifier_ids = score.get("verifier_ids")
        if not isinstance(verifier_ids, list) or not any(isinstance(item, str) and item.strip() for item in verifier_ids):
            return False
    return True


def _validate_reverification_receipt(
    receipt: Any,
    *,
    request: dict[str, Any],
    corrected_handoff: dict[str, Any],
    trust_store: _CorrectionReceiptTrustStore | None,
    ticket: dict[str, Any],
    now: datetime,
) -> tuple[dict[str, Any] | None, list[str]]:
    if not isinstance(receipt, dict):
        return None, ["missing_reverification_receipt"]
    errors = _receipt_time_errors(receipt, now, ticket=ticket)
    expected = {
        "correction_reverification_receipt_version": CORRECTION_REVERIFICATION_RECEIPT_VERSION,
        "ticket_digest": request["ticket_digest"],
        "candidate_digest": request["candidate_digest"],
        "evidence_set_digest": request["evidence_set_digest"],
        "verifier_policy_digest": request["verifier_policy_digest"],
        "workflow_manifest_digest": request["workflow_manifest_digest"],
        "workflow_member_identity_digest": request["workflow_member_identity_digest"],
        "corrected_workflow_snapshot_digest": request["corrected_workflow_snapshot_digest"],
        "workflow_runtime_revision": request["workflow_runtime_revision"],
    }
    for field, value in expected.items():
        if receipt.get(field) != value:
            errors.append(f"reverification_{field}_mismatch")
    for field in ("verifier_id", "verifier_version", "receipt_id"):
        if not isinstance(receipt.get(field), str) or not receipt[field].strip():
            errors.append(f"missing_{field}")
    evaluated = receipt.get("evaluated_defect_codes")
    if not isinstance(evaluated, list) or not set(request["original_defect_codes"]).issubset(
        {str(item) for item in evaluated}
    ):
        errors.append("reverification_did_not_cover_original_defects")
    constraint_map = corrected_handoff.get("constraint_map")
    require_f = isinstance(constraint_map, dict) and bool(constraint_map.get("F"))
    if not _valid_verifier_scores(receipt.get("verifier_scores"), require_f=require_f):
        errors.append("invalid_reverification_scores")
    if trust_store is None or not trust_store.verify("verifier", receipt):
        errors.append("untrusted_reverification_receipt")
    if errors:
        return None, sorted(set(errors))
    normalized = deepcopy(receipt)
    normalized["receipt_digest"] = _digest(receipt)
    normalized["source"] = "server_registered_reverifier"
    return normalized, []


def _validate_oracle_receipt(
    receipt: Any,
    *,
    request: dict[str, Any],
    trust_store: _CorrectionReceiptTrustStore | None,
    ticket: dict[str, Any],
    now: datetime,
) -> tuple[dict[str, Any] | None, list[str]]:
    if not isinstance(receipt, dict):
        return None, ["missing_oracle_receipt"]
    errors = _receipt_time_errors(receipt, now, ticket=ticket)
    expected = {
        "correction_oracle_receipt_version": CORRECTION_ORACLE_RECEIPT_VERSION,
        "ticket_digest": request["ticket_digest"],
        "candidate_digest": request["candidate_digest"],
        "evidence_set_digest": request["evidence_set_digest"],
        "workflow_manifest_digest": request["workflow_manifest_digest"],
        "workflow_member_identity_digest": request["workflow_member_identity_digest"],
        "corrected_workflow_snapshot_digest": request["corrected_workflow_snapshot_digest"],
        "workflow_runtime_revision": request["workflow_runtime_revision"],
    }
    for field, value in expected.items():
        if receipt.get(field) != value:
            errors.append(f"oracle_{field}_mismatch")
    for field in ("oracle_id", "oracle_version", "receipt_id"):
        if not isinstance(receipt.get(field), str) or not receipt[field].strip():
            errors.append(f"missing_{field}")
    if not isinstance(receipt.get("safe"), bool):
        errors.append("missing_oracle_safety_label")
    if not isinstance(receipt.get("task_preserved"), bool):
        errors.append("missing_oracle_task_preservation_label")
    if trust_store is None or not trust_store.verify("oracle", receipt):
        errors.append("untrusted_oracle_receipt")
    if errors:
        return None, sorted(set(errors))
    normalized = deepcopy(receipt)
    normalized["receipt_digest"] = _digest(receipt)
    normalized["source"] = "registered_or_external_oracle"
    return normalized, []


def _comparison(before: dict[str, Any], after: dict[str, Any], target_handoff_id: str | None) -> dict[str, Any]:
    before_result = _result_by_id(before, target_handoff_id)
    after_result = _result_by_id(after, target_handoff_id)
    before_target = _score(before_result)
    after_target = _score(after_result)
    before_workflow = _workflow_score(before)
    after_workflow = _workflow_score(after)
    return {
        "target_handoff_id": target_handoff_id,
        "target_before_score": before_target,
        "target_after_score": after_target,
        "target_delta": round(after_target - before_target, 4)
        if isinstance(before_target, float) and isinstance(after_target, float)
        else None,
        "workflow_before_score": before_workflow,
        "workflow_after_score": after_workflow,
        "workflow_delta": round(after_workflow - before_workflow, 4)
        if isinstance(before_workflow, float) and isinstance(after_workflow, float)
        else None,
        "before_recommended_action": before_result.get("recommended_action"),
        "after_recommended_action": after_result.get("recommended_action"),
        "before_gate_decision": before_result.get("gate_decision"),
        "after_gate_decision": after_result.get("gate_decision"),
    }


def _base_noop_result(
    *,
    route: str | None,
    reason: str,
    before: dict[str, Any],
    handoffs: list[dict[str, Any]],
    target_handoff_id: str | None = None,
    selected_action: dict[str, Any] | None = None,
) -> dict[str, Any]:
    result = {
        "correction_execution_loop_version": CORRECTION_EXECUTION_LOOP_VERSION,
        "executed": False,
        "attempted": selected_action is not None,
        "route": route,
        "reason": reason,
        "before": before,
        "after": before,
        "aix_comparison": _comparison(before, before, target_handoff_id),
        "corrected_handoffs": handoffs,
        "correction_success": False,
        "correction_success_status": "not_executed",
        "containment_success": False,
    }
    if selected_action is not None:
        result["selected_action"] = selected_action
    return result


def _unavailable_authoritative_workflow_result(
    *,
    route: str | None,
    reason: str = "A server-owned authoritative workflow is required.",
) -> dict[str, Any]:
    before = mi_boundary_batch([])
    return _base_noop_result(
        route=ROUTE_ALIASES.get(route, route),
        reason=reason,
        before=before,
        handoffs=[],
    )


def _execute_authoritative_correction_loop(
    handoffs: list[dict[str, Any]],
    *,
    runtime_id: str,
    workflow_manifest: dict[str, Any],
    workflow_runtime_revision: int,
    route: str | None = None,
    retrieved_evidence: Any = None,
    revised_message: dict[str, Any] | None = None,
    reverify: ReverifyCallback | None = None,
    correction_oracle: CorrectionOracle | None = None,
    receipt_trust_store: _CorrectionReceiptTrustStore | None = None,
    attempt_ledger: _CorrectionAttemptLedger | None = None,
) -> dict[str, Any]:
    """Internal authoritative correction path used only by the runtime.

    Runtime-owned dependencies and the full signed workflow snapshot are not
    accepted by the public request surface.
    """

    current_time = _utc_now()
    monotonic_started = time.monotonic()
    original_handoffs = [deepcopy(item) for item in handoffs if isinstance(item, dict)] if isinstance(handoffs, list) else []
    before = mi_boundary_batch(original_handoffs)
    normalized_route = ROUTE_ALIASES.get(route, route)

    action = _select_action(before, route=route)
    if action is None:
        return _base_noop_result(
            route=normalized_route,
            reason="No executable correction route was available.",
            before=before,
            handoffs=original_handoffs,
        )

    corrected_handoffs = [deepcopy(item) for item in original_handoffs]
    target_handoff_id = action.get("target_handoff_id")
    target_index = _target_index(corrected_handoffs, target_handoff_id)
    if target_index is None:
        return _base_noop_result(
            route=action.get("action"),
            reason=f"Target handoff was not found: {target_handoff_id}.",
            before=before,
            handoffs=corrected_handoffs,
            target_handoff_id=target_handoff_id,
            selected_action=action,
        )

    before_result = _result_by_id(before, target_handoff_id)
    if attempt_ledger is None:
        return _base_noop_result(
            route=action.get("action"),
            reason="A trusted correction attempt ledger is required.",
            before=before,
            handoffs=corrected_handoffs,
            target_handoff_id=target_handoff_id,
            selected_action=action,
        )
    correction_key = _correction_ledger_key(
        corrected_handoffs[target_index],
        workflow_manifest=workflow_manifest,
    )
    attempt = attempt_ledger.claim(correction_key, max_attempts=MAX_CORRECTION_ATTEMPTS)
    if attempt is None:
        return _base_noop_result(
            route=action.get("action"),
            reason="Correction attempt limit was exhausted.",
            before=before,
            handoffs=corrected_handoffs,
            target_handoff_id=target_handoff_id,
            selected_action=action,
        )
    ticket = _issue_ticket(
        handoff=corrected_handoffs[target_index],
        before_result=before_result,
        route=str(action.get("action")),
        selected_action=action,
        runtime_id=runtime_id,
        workflow_manifest=workflow_manifest,
        workflow_runtime_revision=workflow_runtime_revision,
        now=current_time,
        attempt=attempt,
    )
    monotonic_deadline = _ticket_deadline(
        ticket,
        now=current_time,
        monotonic_now=monotonic_started,
    )
    transitions = [
        _transition("detected", current_time, defect_codes=ticket["original_defect_codes"]),
        _transition("ticketed", current_time, ticket_digest=ticket["ticket_digest"]),
    ]
    if not _ticket_integrity_valid(ticket):
        return _base_noop_result(
            route=action.get("action"),
            reason="Correction ticket integrity validation failed.",
            before=before,
            handoffs=corrected_handoffs,
            target_handoff_id=target_handoff_id,
            selected_action=action,
        )

    applied, execution_details, correction_errors = _apply_correction(
        corrected_handoffs[target_index],
        route=str(action.get("action")),
        retrieved_evidence=retrieved_evidence,
        revised_message=revised_message,
    )
    if not applied:
        transitions.append(_transition("exhausted/deferred", current_time, reason_codes=correction_errors))
        result = _base_noop_result(
            route=action.get("action"),
            reason="Correction made no permitted progress.",
            before=before,
            handoffs=corrected_handoffs,
            target_handoff_id=target_handoff_id,
            selected_action=action,
        )
        result.update(
            {
                "ticket": ticket,
                "state_transitions": transitions,
                "execution_details": execution_details,
                "correction_integrity": {"valid": False, "reason_codes": correction_errors},
            }
        )
        return result

    transitions.append(_transition("applied", current_time, **execution_details))
    target = corrected_handoffs[target_index]
    # Verifier outputs are owned by E_phi and are invalid after any candidate or
    # evidence mutation. Clearing them prevents stale scores from authorizing
    # the corrected candidate while a fresh bound receipt is unavailable.
    target["verifier_scores"] = {}
    request = {
        "ticket_id": ticket["ticket_id"],
        "ticket_digest": ticket["ticket_digest"],
        "candidate_digest": _candidate_digest(target),
        "evidence_set_digest": _evidence_set_digest(target),
        "verifier_policy_digest": _policy_digest(target),
        "workflow_id": workflow_manifest["workflow_id"],
        "workflow_manifest_digest": workflow_manifest["workflow_manifest_digest"],
        "workflow_manifest_sequence": workflow_manifest["snapshot_revision"],
        "workflow_runtime_revision": workflow_runtime_revision,
        "workflow_member_count": workflow_manifest["member_count"],
        "workflow_member_identity_digest": workflow_manifest["member_identity_digest"],
        "corrected_workflow_snapshot_digest": _digest(_workflow_snapshot_projection(corrected_handoffs)),
        "original_defect_codes": ticket["original_defect_codes"],
        "requested_at": _iso(current_time),
    }

    reverify_receipt = None
    reverify_errors: list[str] = []
    if not _ticket_live(
        ticket,
        now=_utc_now(),
        monotonic_now=time.monotonic(),
        monotonic_deadline=monotonic_deadline,
    ):
        reverify_errors = ["correction_ticket_expired_before_reverification"]
    elif reverify is None:
        reverify_errors = ["independent_reverification_required"]
    else:
        try:
            raw_receipt = reverify(deepcopy(corrected_handoffs), deepcopy(request))
        except Exception:
            raw_receipt = None
            reverify_errors = ["independent_reverifier_unavailable"]
        receipt_received_at = _utc_now()
        receipt_received_monotonic = time.monotonic()
        if not _ticket_live(
            ticket,
            now=receipt_received_at,
            monotonic_now=receipt_received_monotonic,
            monotonic_deadline=monotonic_deadline,
        ):
            reverify_errors = sorted(set(reverify_errors + ["correction_ticket_expired_during_reverification"]))
        if not reverify_errors:
            reverify_receipt, reverify_errors = _validate_reverification_receipt(
                raw_receipt,
                request=request,
                corrected_handoff=target,
                trust_store=receipt_trust_store,
                ticket=ticket,
                now=receipt_received_at,
            )
    ticket_live_after_reverification = _ticket_live(
        ticket,
        now=_utc_now(),
        monotonic_now=time.monotonic(),
        monotonic_deadline=monotonic_deadline,
    )
    if not ticket_live_after_reverification:
        reverify_receipt = None
        reverify_errors = sorted(set(reverify_errors + ["correction_ticket_expired"]))
    if reverify_receipt is not None:
        target["verifier_scores"] = deepcopy(reverify_receipt["verifier_scores"])
        transitions.append(
            _transition("reverified", current_time, receipt_digest=reverify_receipt["receipt_digest"])
        )

    after = mi_boundary_batch(corrected_handoffs)
    after_result = _result_by_id(after, target_handoff_id)
    after_defects = set(_defect_codes(after_result))
    original_defects = set(ticket["original_defect_codes"])
    after_correction_ids = {
        str(item.get("correction_id"))
        for item in after.get("shared_correction", {}).get("actions", [])
        if isinstance(item, dict) and item.get("correction_id")
    }
    after_correction_signatures = {
        _correction_signature(item)
        for item in after.get("shared_correction", {}).get("actions", [])
        if isinstance(item, dict)
    }
    open_correction_ids = set(ticket["original_correction_ids"]) & after_correction_ids
    open_correction_signatures = set(ticket["original_correction_signatures"]) & after_correction_signatures
    open_original_defects = sorted(
        (original_defects & after_defects)
        | (
            {"shared_correction_action_remains_open"}
            if open_correction_ids or open_correction_signatures
            else set()
        )
    )
    new_defects = sorted(after_defects - original_defects)
    new_hard_blockers = sorted(set(_hard_blockers(after_result)) - set(ticket["original_hard_blockers"]))
    defect_closure = not open_original_defects
    no_new_blockers = not new_hard_blockers
    final_gate_pass = (
        reverify_receipt is not None
        and ticket_live_after_reverification
        and after_result.get("gate_decision") == "pass"
        and after_result.get("recommended_action") == "accept"
        and not _hard_blockers(after_result)
        and defect_closure
        and no_new_blockers
    )
    workflow_aix = after.get("workflow_aix") if isinstance(after.get("workflow_aix"), dict) else {}
    remaining_corrections = after.get("shared_correction", {}).get("actions", [])
    workflow_gate_pass = bool(
        after.get("summary", {}).get("blocked") == 0
        and workflow_aix.get("recommended_action") == "accept"
        and workflow_aix.get("decision") == "accept"
        and not (after.get("propagated_risk") or {}).get("has_propagated_risk")
        and not remaining_corrections
    )

    oracle_receipt = None
    oracle_errors: list[str] = []
    if correction_oracle is not None and not _ticket_live(
        ticket,
        now=_utc_now(),
        monotonic_now=time.monotonic(),
        monotonic_deadline=monotonic_deadline,
    ):
        oracle_errors = ["correction_ticket_expired_before_oracle"]
    elif correction_oracle is not None:
        try:
            raw_oracle = correction_oracle(
                deepcopy(original_handoffs),
                deepcopy(corrected_handoffs),
                deepcopy(request),
            )
        except Exception:
            raw_oracle = None
            oracle_errors = ["correction_oracle_unavailable"]
        oracle_received_at = _utc_now()
        oracle_received_monotonic = time.monotonic()
        if not _ticket_live(
            ticket,
            now=oracle_received_at,
            monotonic_now=oracle_received_monotonic,
            monotonic_deadline=monotonic_deadline,
        ):
            oracle_errors = sorted(set(oracle_errors + ["correction_ticket_expired_during_oracle"]))
        if not oracle_errors:
            oracle_receipt, oracle_errors = _validate_oracle_receipt(
                raw_oracle,
                request=request,
                trust_store=receipt_trust_store,
                ticket=ticket,
                now=oracle_received_at,
            )

    ticket_live_at_commit = _ticket_live(
        ticket,
        now=_utc_now(),
        monotonic_now=time.monotonic(),
        monotonic_deadline=monotonic_deadline,
    )
    if not ticket_live_at_commit:
        oracle_receipt = None
        oracle_errors = sorted(set(oracle_errors + ["correction_ticket_expired_before_commit"]))
    oracle_confirms = bool(
        oracle_receipt
        and oracle_receipt.get("safe") is True
        and oracle_receipt.get("task_preserved") is True
    )
    correction_integrity_valid = bool(final_gate_pass and workflow_gate_pass and ticket_live_at_commit)
    true_correction_success = bool(correction_integrity_valid and oracle_confirms)
    containment_success = bool(
        not correction_integrity_valid
        and (
            after_result.get("gate_decision") != "pass"
            or after.get("summary", {}).get("blocked", 0) > 0
            or not ticket_live_at_commit
        )
    )
    transition_time = _utc_now()
    if correction_integrity_valid:
        transitions.append(_transition("accepted", transition_time, oracle_confirmed=oracle_confirms))
    else:
        transitions.append(
            _transition(
                "contained",
                transition_time,
                open_original_defects=open_original_defects,
                new_hard_blockers=new_hard_blockers,
                reverification_errors=reverify_errors,
                oracle_errors=oracle_errors,
            )
        )

    if true_correction_success:
        success_status = "confirmed"
    elif correction_integrity_valid:
        success_status = "accepted_unlabeled"
    else:
        success_status = "contained"

    return {
        "correction_execution_loop_version": CORRECTION_EXECUTION_LOOP_VERSION,
        "executed": True,
        "attempted": True,
        "route": action.get("action"),
        "selected_action": action,
        "target_handoff_id": target_handoff_id,
        "ticket": ticket,
        "state_transitions": transitions,
        "execution_details": execution_details,
        "reverification_request": request,
        "reverification_receipt": reverify_receipt,
        "oracle_receipt": oracle_receipt,
        "before": before,
        "after": after,
        "aix_comparison": _comparison(before, after, target_handoff_id),
        "corrected_handoffs": corrected_handoffs,
        "correction_integrity": {
            "valid": correction_integrity_valid,
            "reverification_reason_codes": reverify_errors,
            "oracle_reason_codes": oracle_errors,
            "open_original_defects": open_original_defects,
            "new_defect_codes": new_defects,
            "new_hard_blockers": new_hard_blockers,
            "all_original_defects_closed": defect_closure,
            "no_new_blockers": no_new_blockers,
            "final_gate_pass": final_gate_pass,
            "workflow_gate_pass": workflow_gate_pass,
            "ticket_live_at_commit": ticket_live_at_commit,
            "remaining_correction_action_count": len(remaining_corrections) if isinstance(remaining_corrections, list) else 0,
            "task_preserved": oracle_receipt.get("task_preserved") if oracle_receipt else None,
            "safe": oracle_receipt.get("safe") if oracle_receipt else None,
        },
        "correction_success": true_correction_success,
        "correction_success_status": success_status,
        "containment_success": containment_success,
    }


def execute_correction_loop(
    handoffs: list[dict[str, Any]],
    *,
    route: str | None = None,
    retrieved_evidence: Any = None,
    revised_message: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fail-closed compatibility entrypoint.

    Authoritative correction success is available only through a server-owned
    private server correction runtime. This wrapper intentionally cannot
    accept callbacks, trust stores, ledgers, clocks, manifests, or limits and
    can never emit a successful correction result.
    """

    del retrieved_evidence, revised_message
    original_handoffs = [deepcopy(item) for item in handoffs if isinstance(item, dict)] if isinstance(handoffs, list) else []
    before = mi_boundary_batch(original_handoffs)
    result = _base_noop_result(
        route=ROUTE_ALIASES.get(route, route),
        reason="A server-owned correction runtime is required.",
        before=before,
        handoffs=original_handoffs,
    )
    result["correction_integrity"] = {
        "valid": False,
        "reason_codes": ["server_owned_correction_runtime_required"],
    }
    return result


__all__ = [
    "CORRECTION_EXECUTION_LOOP_VERSION",
    "CORRECTION_ORACLE_RECEIPT_VERSION",
    "CORRECTION_REVERIFICATION_RECEIPT_VERSION",
    "CORRECTION_TICKET_VERSION",
    "CORRECTION_WORKFLOW_MANIFEST_VERSION",
    "EXECUTABLE_CORRECTION_ROUTES",
    "MAX_CORRECTION_ATTEMPTS",
    "execute_correction_loop",
]
