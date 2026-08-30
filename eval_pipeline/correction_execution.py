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
import hmac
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
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from eval_pipeline.mi_boundary_gate import mi_boundary_batch


CORRECTION_EXECUTION_LOOP_VERSION = "0.3"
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
CORRECTION_TRACE_VERSION = "aana.correction_trace.v1"
CORRECTION_OPERATION_LEASE_SECONDS = 30
CORRECTION_SUCCESS_SEQUENCE = (
    "detected",
    "ticketed",
    "applied",
    "reverified",
    "final_gate_committed",
    "oracle_confirmed",
    "confirmed_success",
)
CONSEQUENTIAL_CORRECTION_SUCCESS_SEQUENCE = (
    "detected",
    "ticketed",
    "applied",
    "reverified",
    "final_gate_committed",
    "oracle_confirmed",
    "awaiting_execution",
    "execution_outcome_committed",
    "confirmed_success",
)

ReverifyCallback = Callable[[list[dict[str, Any]], dict[str, Any]], dict[str, Any]]
CorrectionOracle = Callable[[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]], dict[str, Any]]


class _CorrectionAttemptLedger:
    """Durable atomic attempt ledger owned by a correction runtime.

    A file-backed SQLite database is required deliberately: a new process or a
    caller-created in-memory object must not reset the attempt count. Only
    digests and timestamps are stored.
    """

    def __init__(
        self,
        path: str | pathlib.Path,
        *,
        runtime_id: str,
        state_keys: dict[str, str | bytes],
        active_state_key_id: str,
    ) -> None:
        if str(path) == ":memory:":
            raise ValueError("Correction attempt ledgers must be file-backed.")
        if not isinstance(runtime_id, str) or not runtime_id.strip():
            raise ValueError("Correction attempt ledgers require a stable runtime_id.")
        self.path = pathlib.Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Runtime display/deployment names are not an authorization namespace:
        # changing one must never create a fresh correction budget.
        self.runtime_id = CORRECTION_ATTEMPT_LEDGER_NAMESPACE
        if not isinstance(state_keys, dict) or not state_keys:
            raise ValueError("Correction persistence requires a managed state-key ring.")
        normalized_keys: dict[str, bytes] = {}
        for key_id, value in state_keys.items():
            if not isinstance(key_id, str) or not key_id.strip():
                raise ValueError("Correction state-key IDs must be non-empty strings.")
            raw = value.encode("utf-8") if isinstance(value, str) else value
            if not isinstance(raw, bytes) or len(raw) < 32:
                raise ValueError("Correction state keys require at least 32 bytes of entropy.")
            normalized_keys[key_id.strip()] = raw
        if active_state_key_id not in normalized_keys:
            raise ValueError("The active correction state-key ID must exist in the key ring.")
        self._state_keys = MappingProxyType(normalized_keys)
        self._active_state_key_id = active_state_key_id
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
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS correction_operations (
                    operation_id TEXT PRIMARY KEY,
                    correction_key TEXT NOT NULL,
                    request_key TEXT NOT NULL UNIQUE,
                    attempt INTEGER NOT NULL,
                    state TEXT NOT NULL,
                    state_version INTEGER NOT NULL,
                    state_key_id TEXT NOT NULL,
                    checkpoint_nonce BLOB,
                    checkpoint_ciphertext BLOB,
                    result_nonce BLOB,
                    result_ciphertext BLOB,
                    lease_owner TEXT,
                    lease_token TEXT,
                    lease_expires_at TEXT,
                    terminal_state TEXT,
                    trace_ref TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS correction_operations_one_active
                ON correction_operations(correction_key)
                WHERE terminal_state IS NULL
                """
            )
            operation_columns = {
                str(row[1]) for row in connection.execute("PRAGMA table_info(correction_operations)").fetchall()
            }
            if "base_runtime_revision" not in operation_columns:
                connection.execute(
                    "ALTER TABLE correction_operations ADD COLUMN base_runtime_revision INTEGER NOT NULL DEFAULT 0"
                )
            if "workflow_lineage_scope_digest" not in operation_columns:
                connection.execute(
                    "ALTER TABLE correction_operations ADD COLUMN workflow_lineage_scope_digest TEXT NOT NULL DEFAULT ''"
                )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS correction_trace_events (
                    operation_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    event_id TEXT NOT NULL UNIQUE,
                    state TEXT NOT NULL,
                    previous_auth_tag TEXT NOT NULL,
                    payload_commitment TEXT NOT NULL,
                    auth_tag TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    PRIMARY KEY (operation_id, sequence),
                    FOREIGN KEY (operation_id) REFERENCES correction_operations(operation_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS correction_outbox (
                    outbox_id TEXT PRIMARY KEY,
                    operation_id TEXT NOT NULL,
                    event_id TEXT NOT NULL UNIQUE,
                    delivery_status TEXT NOT NULL,
                    attempt_count INTEGER NOT NULL,
                    lease_key_id TEXT,
                    lease_digest TEXT,
                    lease_expires_at TEXT,
                    delivered_at TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (operation_id) REFERENCES correction_operations(operation_id),
                    FOREIGN KEY (event_id) REFERENCES correction_trace_events(event_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS correction_receipt_registry (
                    role TEXT NOT NULL,
                    key_token TEXT NOT NULL,
                    receipt_token TEXT NOT NULL,
                    body_commitment TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    PRIMARY KEY (role, key_token, receipt_token)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS correction_workflow_state (
                    lineage_scope_digest TEXT PRIMARY KEY,
                    manifest_digest TEXT NOT NULL,
                    runtime_revision INTEGER NOT NULL,
                    state_key_id TEXT NOT NULL,
                    snapshot_nonce BLOB NOT NULL,
                    snapshot_ciphertext BLOB NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            workflow_columns = {
                str(row[1]) for row in connection.execute("PRAGMA table_info(correction_workflow_state)").fetchall()
            }
            if "quarantine_commitment" not in workflow_columns:
                connection.execute(
                    "ALTER TABLE correction_workflow_state ADD COLUMN quarantine_commitment TEXT"
                )
        finally:
            connection.close()

    def claim(self, correction_key: str, *, max_attempts: int) -> int | None:
        if not isinstance(correction_key, str) or not correction_key:
            raise ValueError("Correction attempt keys must be non-empty digests.")
        correction_key = self._commitment("correction-scope", correction_key)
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

        lineage_value = {
            "tenant_id": manifest.get("tenant_id"),
            "lineage_id": manifest.get("lineage_id"),
        }
        lineage_candidates = [
            self._commitment("workflow-revision-lineage", lineage_value, key_id=key_id)
            for key_id in self._state_keys
        ]
        lineage_scope_digest = self._commitment("workflow-revision-lineage", lineage_value)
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
                placeholders = ",".join("?" for _ in lineage_candidates)
                row = connection.execute(
                    f"""
                    SELECT highest_revision, revocation_epoch, manifest_digest
                    FROM correction_workflow_revisions
                    WHERE lineage_scope_digest IN ({placeholders})
                    """,
                    tuple(lineage_candidates),
                ).fetchone()
                if row is not None:
                    stored_scope_row = connection.execute(
                        f"SELECT lineage_scope_digest FROM correction_workflow_revisions "
                        f"WHERE lineage_scope_digest IN ({placeholders}) LIMIT 1",
                        tuple(lineage_candidates),
                    ).fetchone()
                    stored_lineage_scope_digest = str(stored_scope_row["lineage_scope_digest"])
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
                        (revision, revocation_epoch, manifest_digest, updated_at, stored_lineage_scope_digest),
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
        lineage_value = {
            "tenant_id": manifest.get("tenant_id"),
            "lineage_id": manifest.get("lineage_id"),
        }
        lineage_candidates = [
            self._commitment("workflow-revision-lineage", lineage_value, key_id=key_id)
            for key_id in self._state_keys
        ]
        placeholders = ",".join("?" for _ in lineage_candidates)
        connection = self._connect()
        try:
            row = connection.execute(
                f"""
                SELECT highest_revision, revocation_epoch, manifest_digest
                FROM correction_workflow_revisions
                WHERE lineage_scope_digest IN ({placeholders})
                """,
                tuple(lineage_candidates),
            ).fetchone()
        finally:
            connection.close()
        return bool(
            row is not None
            and int(row["highest_revision"]) == int(manifest.get("snapshot_revision") or 0)
            and int(row["revocation_epoch"]) == int(manifest.get("revocation_epoch") or 0)
            and str(row["manifest_digest"]) == str(manifest.get("workflow_manifest_digest") or "")
        )

    def _derived_key(self, key_id: str, domain: str) -> bytes:
        raw = self._state_keys.get(key_id)
        if raw is None:
            raise ValueError("The persisted correction state key is unavailable.")
        return hmac.new(raw, f"aana:{domain}:v1".encode("utf-8"), hashlib.sha256).digest()

    def _commitment(self, domain: str, value: Any, *, key_id: str | None = None) -> str:
        selected = key_id or self._active_state_key_id
        return hmac.new(
            self._derived_key(selected, f"commitment:{domain}"),
            _canonical_json(value).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def _seal(self, value: Any, *, aad: str, key_id: str | None = None) -> tuple[str, bytes, bytes]:
        selected = key_id or self._active_state_key_id
        nonce = secrets.token_bytes(12)
        plaintext = _canonical_json(value).encode("utf-8")
        ciphertext = AESGCM(self._derived_key(selected, "sealed-state")).encrypt(
            nonce,
            plaintext,
            f"aana-correction:{aad}".encode("utf-8"),
        )
        return selected, nonce, ciphertext

    def _open(self, key_id: str, nonce: bytes, ciphertext: bytes, *, aad: str) -> Any:
        plaintext = AESGCM(self._derived_key(key_id, "sealed-state")).decrypt(
            bytes(nonce),
            bytes(ciphertext),
            f"aana-correction:{aad}".encode("utf-8"),
        )
        return json.loads(plaintext.decode("utf-8"))

    def correction_request_key(self, value: Any) -> str:
        """Return a domain-separated, non-dictionary request commitment."""

        return self._commitment("request", value)

    def correction_request_keys(self, value: Any) -> list[str]:
        """Return lookup commitments for every retained key, active key first."""

        key_ids = [self._active_state_key_id, *sorted(
            key_id for key_id in self._state_keys if key_id != self._active_state_key_id
        )]
        return [self._commitment("request", value, key_id=key_id) for key_id in key_ids]

    def terminal_operation_for_request(self, request_key: str | list[str]) -> str | None:
        request_keys = [request_key] if isinstance(request_key, str) else list(request_key)
        if not request_keys:
            return None
        placeholders = ",".join("?" for _ in request_keys)
        connection = self._connect()
        try:
            row = connection.execute(
                f"SELECT operation_id FROM correction_operations WHERE request_key IN ({placeholders}) "
                "AND terminal_state IS NOT NULL ORDER BY created_at LIMIT 1",
                tuple(request_keys),
            ).fetchone()
            return str(row["operation_id"]) if row is not None else None
        finally:
            connection.close()

    def register_workflow_state(
        self,
        manifest: dict[str, Any],
        authoritative_handoffs: list[dict[str, Any]],
    ) -> dict[str, Any]:
        lineage_value = {"tenant_id": manifest.get("tenant_id"), "lineage_id": manifest.get("lineage_id")}
        lineage_candidates = [
            self._commitment("workflow-lineage", lineage_value, key_id=key_id)
            for key_id in self._state_keys
        ]
        active_lineage_scope_digest = self._commitment("workflow-lineage", lineage_value)
        manifest_digest = str(manifest.get("workflow_manifest_digest") or "")
        with self._lock:
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                placeholders = ",".join("?" for _ in lineage_candidates)
                row = connection.execute(
                    f"SELECT * FROM correction_workflow_state WHERE lineage_scope_digest IN ({placeholders}) "
                    "ORDER BY updated_at DESC LIMIT 1",
                    tuple(lineage_candidates),
                ).fetchone()
                if row is not None:
                    lineage_scope_digest = str(row["lineage_scope_digest"])
                    if str(row["manifest_digest"]) != manifest_digest:
                        next_revision = int(row["runtime_revision"]) + 1
                        key_id, nonce, ciphertext = self._seal(
                            authoritative_handoffs,
                            aad=f"workflow:{lineage_scope_digest}",
                        )
                        connection.execute(
                            "UPDATE correction_workflow_state SET manifest_digest = ?, runtime_revision = ?, "
                            "state_key_id = ?, snapshot_nonce = ?, snapshot_ciphertext = ?, "
                            "quarantine_commitment = NULL, updated_at = ? "
                            "WHERE lineage_scope_digest = ?",
                            (
                                manifest_digest, next_revision, key_id, nonce, ciphertext,
                                _iso(_utc_now()), lineage_scope_digest,
                            ),
                        )
                        connection.execute("COMMIT")
                        return {
                            "lineage_scope_digest": lineage_scope_digest,
                            "runtime_revision": next_revision,
                            "handoffs": deepcopy(authoritative_handoffs),
                            "quarantined": False,
                        }
                    connection.execute("COMMIT")
                    return {
                        "lineage_scope_digest": lineage_scope_digest,
                        "runtime_revision": int(row["runtime_revision"]),
                        "handoffs": self._open(
                            str(row["state_key_id"]),
                            row["snapshot_nonce"],
                            row["snapshot_ciphertext"],
                            aad=f"workflow:{lineage_scope_digest}",
                        ),
                        "quarantined": bool(row["quarantine_commitment"]),
                    }
                lineage_scope_digest = active_lineage_scope_digest
                key_id, nonce, ciphertext = self._seal(
                    authoritative_handoffs,
                    aad=f"workflow:{lineage_scope_digest}",
                )
                now_text = _iso(_utc_now())
                connection.execute(
                    """
                    INSERT INTO correction_workflow_state
                    (lineage_scope_digest, manifest_digest, runtime_revision, state_key_id,
                     snapshot_nonce, snapshot_ciphertext, updated_at)
                    VALUES (?, ?, 1, ?, ?, ?, ?)
                    ON CONFLICT(lineage_scope_digest) DO UPDATE SET
                        manifest_digest = excluded.manifest_digest,
                        runtime_revision = 1,
                        state_key_id = excluded.state_key_id,
                        snapshot_nonce = excluded.snapshot_nonce,
                        snapshot_ciphertext = excluded.snapshot_ciphertext,
                        updated_at = excluded.updated_at
                    """,
                    (lineage_scope_digest, manifest_digest, key_id, nonce, ciphertext, now_text),
                )
                connection.execute("COMMIT")
                return {
                    "lineage_scope_digest": lineage_scope_digest,
                    "runtime_revision": 1,
                    "handoffs": deepcopy(authoritative_handoffs),
                    "quarantined": False,
                }
            except Exception:
                if connection.in_transaction:
                    connection.execute("ROLLBACK")
                raise
            finally:
                connection.close()

    def begin_operation(
        self,
        *,
        correction_key: str,
        request_key: str | list[str],
        lease_owner: str,
        initial_checkpoint: dict[str, Any],
        max_attempts: int,
        workflow_runtime_revision: int = 0,
        workflow_lineage_scope_digest: str = "",
    ) -> dict[str, Any]:
        """Atomically create, resume, replay, or reject one correction operation."""

        request_keys = [request_key] if isinstance(request_key, str) else list(request_key)
        if not request_keys or any(not isinstance(item, str) or not item for item in request_keys):
            raise ValueError("Correction request commitments must be non-empty strings.")
        primary_request_key = request_keys[0]
        correction_keys = [
            self._commitment("correction-scope", correction_key, key_id=key_id)
            for key_id in self._state_keys
        ]
        primary_correction_key = self._commitment("correction-scope", correction_key)
        now = _utc_now()
        now_text = _iso(now)
        lease_expires = _iso(now + timedelta(seconds=CORRECTION_OPERATION_LEASE_SECONDS))
        lease_token = secrets.token_urlsafe(24)
        with self._lock:
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                placeholders = ",".join("?" for _ in request_keys)
                row = connection.execute(
                    f"SELECT * FROM correction_operations WHERE request_key IN ({placeholders}) "
                    "ORDER BY created_at LIMIT 1",
                    tuple(request_keys),
                ).fetchone()
                if row is not None and row["terminal_state"] is not None:
                    connection.execute("COMMIT")
                    return {"status": "replay", "operation_id": str(row["operation_id"])}
                if row is None:
                    correction_placeholders = ",".join("?" for _ in correction_keys)
                    row = connection.execute(
                        f"SELECT * FROM correction_operations WHERE correction_key IN ({correction_placeholders}) "
                        "AND terminal_state IS NULL ORDER BY created_at LIMIT 1",
                        tuple(correction_keys),
                    ).fetchone()
                if row is not None:
                    if str(row["request_key"]) not in request_keys:
                        connection.execute("ROLLBACK")
                        return {"status": "busy"}
                    expires_at = _parse_timestamp(row["lease_expires_at"])
                    lease_live = bool(expires_at is not None and expires_at > now)
                    row_key_id = str(row["state_key_id"])
                    lease_owner_commitment = self._commitment(
                        "operation-lease-owner", lease_owner, key_id=row_key_id
                    )
                    if lease_live and not hmac.compare_digest(
                        str(row["lease_owner"] or ""), lease_owner_commitment
                    ):
                        connection.execute("ROLLBACK")
                        return {"status": "busy"}
                    lease_token_commitment = self._commitment(
                        "operation-lease-token", lease_token, key_id=row_key_id
                    )
                    connection.execute(
                        """
                        UPDATE correction_operations
                        SET lease_owner = ?, lease_token = ?, lease_expires_at = ?, updated_at = ?
                        WHERE operation_id = ? AND terminal_state IS NULL
                        """,
                        (
                            lease_owner_commitment, lease_token_commitment,
                            lease_expires, now_text, row["operation_id"],
                        ),
                    )
                    connection.execute("COMMIT")
                    checkpoint = self._open(
                        str(row["state_key_id"]),
                        row["checkpoint_nonce"],
                        row["checkpoint_ciphertext"],
                        aad=f"operation:{row['operation_id']}:checkpoint",
                    )
                    return {
                        "status": "resume",
                        "operation_id": str(row["operation_id"]),
                        "attempt": int(row["attempt"]),
                        "state": str(row["state"]),
                        "lease_token": lease_token,
                        "checkpoint": checkpoint,
                        "workflow_runtime_revision": int(row["base_runtime_revision"] or workflow_runtime_revision),
                    }

                bounded_max = min(max(1, int(max_attempts)), MAX_CORRECTION_ATTEMPTS)
                correction_placeholders = ",".join("?" for _ in correction_keys)
                attempt_row = connection.execute(
                    f"SELECT correction_key, attempt_count FROM correction_attempts "
                    f"WHERE runtime_id = ? AND correction_key IN ({correction_placeholders}) LIMIT 1",
                    (self.runtime_id, *correction_keys),
                ).fetchone()
                attempt = (int(attempt_row["attempt_count"]) if attempt_row is not None else 0) + 1
                if attempt > bounded_max:
                    connection.execute("ROLLBACK")
                    return {"status": "exhausted"}
                if attempt_row is None:
                    connection.execute(
                        """
                        INSERT INTO correction_attempts
                        (runtime_id, correction_key, attempt_count, first_claimed_at, last_claimed_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (self.runtime_id, primary_correction_key, attempt, now_text, now_text),
                    )
                else:
                    connection.execute(
                        """
                        UPDATE correction_attempts SET attempt_count = ?, last_claimed_at = ?
                        WHERE runtime_id = ? AND correction_key = ?
                        """,
                        (attempt, now_text, self.runtime_id, str(attempt_row["correction_key"])),
                    )
                operation_id = secrets.token_urlsafe(24)
                trace_ref = secrets.token_urlsafe(32)
                key_id, nonce, ciphertext = self._seal(
                    initial_checkpoint,
                    aad=f"operation:{operation_id}:checkpoint",
                )
                lease_owner_commitment = self._commitment(
                    "operation-lease-owner", lease_owner, key_id=key_id
                )
                lease_token_commitment = self._commitment(
                    "operation-lease-token", lease_token, key_id=key_id
                )
                connection.execute(
                    """
                    INSERT INTO correction_operations
                    (operation_id, correction_key, request_key, attempt, state, state_version,
                     state_key_id, checkpoint_nonce, checkpoint_ciphertext, lease_owner,
                     lease_token, lease_expires_at, trace_ref, created_at, updated_at,
                     base_runtime_revision, workflow_lineage_scope_digest)
                    VALUES (?, ?, ?, ?, 'claimed', 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        operation_id,
                        primary_correction_key,
                        primary_request_key,
                        attempt,
                        key_id,
                        nonce,
                        ciphertext,
                        lease_owner_commitment,
                        lease_token_commitment,
                        lease_expires,
                        trace_ref,
                        now_text,
                        now_text,
                        int(workflow_runtime_revision),
                        str(workflow_lineage_scope_digest),
                    ),
                )
                connection.execute("COMMIT")
                return {
                    "status": "new",
                    "operation_id": operation_id,
                    "attempt": attempt,
                    "state": "claimed",
                    "lease_token": lease_token,
                    "checkpoint": deepcopy(initial_checkpoint),
                    "workflow_runtime_revision": int(workflow_runtime_revision),
                }
            except Exception:
                if connection.in_transaction:
                    connection.execute("ROLLBACK")
                raise
            finally:
                connection.close()

    def _append_event_in_transaction(
        self,
        connection: sqlite3.Connection,
        *,
        operation_id: str,
        state: str,
        payload: Any,
        key_id: str,
        occurred_at: str,
    ) -> None:
        prior = connection.execute(
            """
            SELECT sequence, auth_tag FROM correction_trace_events
            WHERE operation_id = ? ORDER BY sequence DESC LIMIT 1
            """,
            (operation_id,),
        ).fetchone()
        sequence = int(prior["sequence"]) + 1 if prior is not None else 1
        previous_auth_tag = str(prior["auth_tag"]) if prior is not None else "0" * 64
        event_id = secrets.token_urlsafe(20)
        payload_commitment = self._commitment("event-payload", payload, key_id=key_id)
        event_body = {
            "operation_id": operation_id,
            "sequence": sequence,
            "event_id": event_id,
            "state": state,
            "previous_auth_tag": previous_auth_tag,
            "payload_commitment": payload_commitment,
            "occurred_at": occurred_at,
        }
        auth_tag = hmac.new(
            self._derived_key(key_id, "trace-event"),
            _canonical_json(event_body).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        connection.execute(
            """
            INSERT INTO correction_trace_events
            (operation_id, sequence, event_id, state, previous_auth_tag,
             payload_commitment, auth_tag, occurred_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                operation_id,
                sequence,
                event_id,
                state,
                previous_auth_tag,
                payload_commitment,
                auth_tag,
                occurred_at,
            ),
        )
        connection.execute(
            """
            INSERT INTO correction_outbox
            (outbox_id, operation_id, event_id, delivery_status, attempt_count, created_at)
            VALUES (?, ?, ?, 'pending', 0, ?)
            """,
            (secrets.token_urlsafe(24), operation_id, event_id, occurred_at),
        )

    def claim_outbox(
        self,
        *,
        consumer_id: str,
        limit: int = 100,
        lease_seconds: int = 60,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Lease privacy-safe correction events for at-least-once delivery."""

        if not isinstance(consumer_id, str) or not consumer_id.strip():
            raise ValueError("Correction outbox consumers require a stable identity.")
        instant = _utc_now(now)
        expires_at = _iso(instant + timedelta(seconds=max(1, min(int(lease_seconds), 3600))))
        bounded_limit = max(1, min(int(limit), 1000))
        claimed: list[dict[str, Any]] = []
        with self._lock:
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                rows = connection.execute(
                    """
                    SELECT correction_outbox.outbox_id, correction_outbox.operation_id,
                           correction_outbox.event_id, correction_outbox.attempt_count,
                           correction_operations.state_key_id AS operation_state_key_id,
                           correction_trace_events.sequence, correction_trace_events.state,
                           correction_trace_events.previous_auth_tag,
                           correction_trace_events.payload_commitment,
                           correction_trace_events.auth_tag, correction_trace_events.occurred_at
                    FROM correction_outbox
                    JOIN correction_trace_events USING (event_id)
                    JOIN correction_operations USING (operation_id)
                    WHERE correction_outbox.delivery_status = 'pending'
                       OR (correction_outbox.delivery_status = 'leased'
                           AND correction_outbox.lease_expires_at <= ?)
                    ORDER BY correction_outbox.created_at, correction_trace_events.sequence
                    LIMIT ?
                    """,
                    (_iso(instant), bounded_limit),
                ).fetchall()
                for row in rows:
                    lease_token = secrets.token_urlsafe(32)
                    key_id = self._active_state_key_id
                    lease_digest = self._commitment(
                        "outbox-lease",
                        {"outbox_id": row["outbox_id"], "lease_token": lease_token, "consumer_id": consumer_id},
                        key_id=key_id,
                    )
                    connection.execute(
                        """
                        UPDATE correction_outbox
                        SET delivery_status = 'leased', attempt_count = attempt_count + 1,
                            lease_key_id = ?, lease_digest = ?, lease_expires_at = ?
                        WHERE outbox_id = ?
                        """,
                        (key_id, lease_digest, expires_at, row["outbox_id"]),
                    )
                    claimed.append(
                        {
                            "outbox_id": str(row["outbox_id"]),
                            "lease_token": lease_token,
                            "consumer_id": consumer_id,
                            "operation_ref": self._commitment(
                                "outbox-operation",
                                row["operation_id"],
                                key_id=str(row["operation_state_key_id"]),
                            ),
                            "event": {
                                "event_id": str(row["event_id"]),
                                "sequence": int(row["sequence"]),
                                "state": str(row["state"]),
                                "previous_auth_tag": str(row["previous_auth_tag"]),
                                "payload_commitment": str(row["payload_commitment"]),
                                "auth_tag": str(row["auth_tag"]),
                                "occurred_at": str(row["occurred_at"]),
                            },
                            "attempt_count": int(row["attempt_count"]) + 1,
                        }
                    )
                connection.execute("COMMIT")
            except Exception:
                if connection.in_transaction:
                    connection.execute("ROLLBACK")
                raise
            finally:
                connection.close()
        return claimed

    def acknowledge_outbox(
        self,
        *,
        outbox_id: str,
        lease_token: str,
        consumer_id: str,
        now: datetime | None = None,
    ) -> bool:
        """Acknowledge one currently leased correction event exactly once."""

        instant = _utc_now(now)
        with self._lock:
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT * FROM correction_outbox WHERE outbox_id = ?",
                    (outbox_id,),
                ).fetchone()
                if row is None or row["delivery_status"] != "leased":
                    connection.execute("ROLLBACK")
                    return False
                key_id = str(row["lease_key_id"] or "")
                expected = self._commitment(
                    "outbox-lease",
                    {"outbox_id": outbox_id, "lease_token": lease_token, "consumer_id": consumer_id},
                    key_id=key_id,
                )
                if (
                    not hmac.compare_digest(str(row["lease_digest"] or ""), expected)
                    or (_parse_timestamp(row["lease_expires_at"]) or instant) <= instant
                ):
                    connection.execute("ROLLBACK")
                    return False
                connection.execute(
                    """
                    UPDATE correction_outbox
                    SET delivery_status = 'delivered', delivered_at = ?,
                        lease_key_id = NULL, lease_digest = NULL, lease_expires_at = NULL
                    WHERE outbox_id = ?
                    """,
                    (_iso(instant), outbox_id),
                )
                connection.execute("COMMIT")
                return True
            finally:
                connection.close()

    def _register_receipt_in_transaction(
        self,
        connection: sqlite3.Connection,
        *,
        role: str,
        receipt: dict[str, Any],
        key_id: str,
        now_text: str,
    ) -> bool:
        key_ids = [key_id, *sorted(candidate for candidate in self._state_keys if candidate != key_id)]
        for candidate_key_id in key_ids:
            candidate_key_token = self._commitment(
                "receipt-key", receipt.get("public_key_id"), key_id=candidate_key_id
            )
            candidate_receipt_token = self._commitment(
                "receipt-id", receipt.get("receipt_id"), key_id=candidate_key_id
            )
            row = connection.execute(
                """
                SELECT body_commitment FROM correction_receipt_registry
                WHERE role = ? AND key_token = ? AND receipt_token = ?
                """,
                (role, candidate_key_token, candidate_receipt_token),
            ).fetchone()
            if row is not None:
                candidate_body = self._commitment("receipt-body", receipt, key_id=candidate_key_id)
                return hmac.compare_digest(str(row["body_commitment"]), candidate_body)
        key_token = self._commitment("receipt-key", receipt.get("public_key_id"), key_id=key_id)
        receipt_token = self._commitment("receipt-id", receipt.get("receipt_id"), key_id=key_id)
        body_commitment = self._commitment("receipt-body", receipt, key_id=key_id)
        connection.execute(
            """
            INSERT INTO correction_receipt_registry
            (role, key_token, receipt_token, body_commitment, first_seen_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (role, key_token, receipt_token, body_commitment, now_text),
        )
        return True

    def commit_stage(
        self,
        operation_id: str,
        lease_token: str,
        *,
        state: str,
        checkpoint: dict[str, Any],
        event_states: list[str],
        event_payload: Any,
        receipt_registration: tuple[str, dict[str, Any]] | None = None,
    ) -> bool:
        now_text = _iso(_utc_now())
        with self._lock:
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT * FROM correction_operations WHERE operation_id = ?",
                    (operation_id,),
                ).fetchone()
                lease_token_commitment = (
                    self._commitment(
                        "operation-lease-token", lease_token, key_id=str(row["state_key_id"])
                    )
                    if row is not None
                    else ""
                )
                if (
                    row is None
                    or row["terminal_state"] is not None
                    or not hmac.compare_digest(str(row["lease_token"] or ""), lease_token_commitment)
                ):
                    connection.execute("ROLLBACK")
                    return False
                key_id = str(row["state_key_id"])
                if receipt_registration is not None and not self._register_receipt_in_transaction(
                    connection,
                    role=receipt_registration[0],
                    receipt=receipt_registration[1],
                    key_id=key_id,
                    now_text=now_text,
                ):
                    connection.execute("ROLLBACK")
                    return False
                for event_state in event_states:
                    self._append_event_in_transaction(
                        connection,
                        operation_id=operation_id,
                        state=event_state,
                        payload=event_payload,
                        key_id=key_id,
                        occurred_at=now_text,
                    )
                _, nonce, ciphertext = self._seal(
                    checkpoint,
                    aad=f"operation:{operation_id}:checkpoint",
                    key_id=key_id,
                )
                connection.execute(
                    """
                    UPDATE correction_operations
                    SET state = ?, state_version = state_version + 1,
                        checkpoint_nonce = ?, checkpoint_ciphertext = ?, updated_at = ?
                    WHERE operation_id = ?
                    """,
                    (state, nonce, ciphertext, now_text, operation_id),
                )
                connection.execute("COMMIT")
                return True
            except Exception:
                if connection.in_transaction:
                    connection.execute("ROLLBACK")
                raise
            finally:
                connection.close()

    def commit_terminal(
        self,
        operation_id: str,
        lease_token: str,
        *,
        terminal_state: str,
        result: dict[str, Any],
        checkpoint: dict[str, Any],
        event_payload: Any,
        workflow_lineage_scope_digest: str,
        workflow_runtime_revision: int,
        corrected_handoffs: list[dict[str, Any]],
        success_expires_at: str | None = None,
    ) -> bool:
        with self._lock:
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                commit_time = _utc_now()
                now_text = _iso(commit_time)
                row = connection.execute(
                    "SELECT * FROM correction_operations WHERE operation_id = ?",
                    (operation_id,),
                ).fetchone()
                if row is None or row["terminal_state"] is not None:
                    connection.execute("ROLLBACK")
                    return False
                lease_token_commitment = self._commitment(
                    "operation-lease-token", lease_token, key_id=str(row["state_key_id"])
                )
                if not hmac.compare_digest(str(row["lease_token"] or ""), lease_token_commitment):
                    connection.execute("ROLLBACK")
                    return False
                base_runtime_revision = int(row["base_runtime_revision"] or workflow_runtime_revision)
                if terminal_state == "confirmed_success":
                    expiry = _parse_timestamp(success_expires_at)
                    if expiry is None or commit_time >= expiry:
                        terminal_state = "contained"
                        result = deepcopy(result)
                        result["correction_success"] = False
                        result["correction_success_status"] = "contained"
                        result["containment_success"] = True
                        event_payload = {
                            "reason_codes": ["correction_ticket_expired_inside_terminal_transaction"]
                        }
                workflow_row = connection.execute(
                    "SELECT * FROM correction_workflow_state WHERE lineage_scope_digest = ?",
                    (workflow_lineage_scope_digest,),
                ).fetchone()
                if workflow_row is None or int(workflow_row["runtime_revision"]) != base_runtime_revision:
                    key_id = str(row["state_key_id"])
                    stale_result = deepcopy(result)
                    stale_result["correction_success"] = False
                    stale_result["correction_success_status"] = "integrity_conflict"
                    stale_result["containment_success"] = True
                    self._append_event_in_transaction(
                        connection,
                        operation_id=operation_id,
                        state="integrity_conflict",
                        payload={"reason_codes": ["workflow_base_revision_superseded"]},
                        key_id=key_id,
                        occurred_at=now_text,
                    )
                    _, checkpoint_nonce, checkpoint_ciphertext = self._seal(
                        checkpoint,
                        aad=f"operation:{operation_id}:checkpoint",
                        key_id=key_id,
                    )
                    _, result_nonce, result_ciphertext = self._seal(
                        stale_result,
                        aad=f"operation:{operation_id}:result",
                        key_id=key_id,
                    )
                    connection.execute(
                        """
                        UPDATE correction_operations
                        SET state = 'integrity_conflict', state_version = state_version + 1,
                            checkpoint_nonce = ?, checkpoint_ciphertext = ?,
                            result_nonce = ?, result_ciphertext = ?, terminal_state = 'integrity_conflict',
                            lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL,
                            updated_at = ?
                        WHERE operation_id = ?
                        """,
                        (
                            checkpoint_nonce, checkpoint_ciphertext, result_nonce,
                            result_ciphertext, now_text, operation_id,
                        ),
                    )
                    connection.execute("COMMIT")
                    return True
                key_id = str(row["state_key_id"])
                self._append_event_in_transaction(
                    connection,
                    operation_id=operation_id,
                    state=terminal_state,
                    payload=event_payload,
                    key_id=key_id,
                    occurred_at=now_text,
                )
                _, checkpoint_nonce, checkpoint_ciphertext = self._seal(
                    checkpoint,
                    aad=f"operation:{operation_id}:checkpoint",
                    key_id=key_id,
                )
                _, result_nonce, result_ciphertext = self._seal(
                    result,
                    aad=f"operation:{operation_id}:result",
                    key_id=key_id,
                )
                if terminal_state == "confirmed_success":
                    workflow_key_id, snapshot_nonce, snapshot_ciphertext = self._seal(
                        corrected_handoffs,
                        aad=f"workflow:{workflow_lineage_scope_digest}",
                    )
                    connection.execute(
                        """
                        UPDATE correction_workflow_state
                        SET runtime_revision = runtime_revision + 1, state_key_id = ?,
                            snapshot_nonce = ?, snapshot_ciphertext = ?, updated_at = ?
                        WHERE lineage_scope_digest = ? AND runtime_revision = ?
                        """,
                        (
                            workflow_key_id,
                            snapshot_nonce,
                            snapshot_ciphertext,
                            now_text,
                            workflow_lineage_scope_digest,
                            base_runtime_revision,
                        ),
                    )
                else:
                    connection.execute(
                        """
                        UPDATE correction_workflow_state
                        SET runtime_revision = runtime_revision + 1, updated_at = ?
                        WHERE lineage_scope_digest = ? AND runtime_revision = ?
                        """,
                        (now_text, workflow_lineage_scope_digest, base_runtime_revision),
                    )
                connection.execute(
                    """
                    UPDATE correction_operations
                    SET state = ?, state_version = state_version + 1,
                        checkpoint_nonce = ?, checkpoint_ciphertext = ?,
                        result_nonce = ?, result_ciphertext = ?, terminal_state = ?,
                        lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL,
                        updated_at = ?
                    WHERE operation_id = ?
                    """,
                    (
                        terminal_state,
                        checkpoint_nonce,
                        checkpoint_ciphertext,
                        result_nonce,
                        result_ciphertext,
                        terminal_state,
                        now_text,
                        operation_id,
                    ),
                )
                connection.execute("COMMIT")
                return True
            except Exception:
                if connection.in_transaction:
                    connection.execute("ROLLBACK")
                raise
            finally:
                connection.close()

    def release_operation(self, operation_id: str, lease_token: str) -> None:
        with self._lock:
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT state_key_id, lease_token, terminal_state FROM correction_operations WHERE operation_id = ?",
                    (operation_id,),
                ).fetchone()
                if row is not None and row["terminal_state"] is None:
                    lease_token_commitment = self._commitment(
                        "operation-lease-token", lease_token, key_id=str(row["state_key_id"])
                    )
                    if hmac.compare_digest(str(row["lease_token"] or ""), lease_token_commitment):
                        connection.execute(
                            """
                            UPDATE correction_operations
                            SET lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL, updated_at = ?
                            WHERE operation_id = ? AND terminal_state IS NULL
                            """,
                            (_iso(_utc_now()), operation_id),
                        )
                connection.execute("COMMIT")
            finally:
                connection.close()

    def _operation_row(self, operation_id: str | None = None, trace_ref: str | None = None) -> sqlite3.Row | None:
        connection = self._connect()
        try:
            if operation_id is not None:
                return connection.execute(
                    "SELECT * FROM correction_operations WHERE operation_id = ?",
                    (operation_id,),
                ).fetchone()
            return connection.execute(
                "SELECT * FROM correction_operations WHERE trace_ref = ?",
                (trace_ref,),
            ).fetchone()
        finally:
            connection.close()

    def terminal_result(self, operation_id: str, *, recovered: bool) -> dict[str, Any]:
        row = self._operation_row(operation_id=operation_id)
        if row is None or row["terminal_state"] is None or row["result_ciphertext"] is None:
            raise ValueError("A committed correction terminal result is unavailable.")
        result = self._open(
            str(row["state_key_id"]),
            row["result_nonce"],
            row["result_ciphertext"],
            aad=f"operation:{operation_id}:result",
        )
        trace = self.trace_projection(operation_id)
        result["correction_trace"] = trace
        result["correction_success"] = self.resolve_success(str(row["trace_ref"]))
        result["correction_success_status"] = (
            "confirmed" if row["terminal_state"] == "confirmed_success" else str(row["terminal_state"])
        )
        result["recovered"] = bool(recovered)
        return result

    def trace_projection(self, operation_id: str) -> dict[str, Any]:
        connection = self._connect()
        try:
            operation = connection.execute(
                "SELECT * FROM correction_operations WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            if operation is None:
                raise ValueError("Unknown correction operation.")
            rows = connection.execute(
                """
                SELECT sequence, event_id, state, previous_auth_tag, payload_commitment,
                       auth_tag, occurred_at
                FROM correction_trace_events WHERE operation_id = ? ORDER BY sequence
                """,
                (operation_id,),
            ).fetchall()
        finally:
            connection.close()
        return {
            "version": CORRECTION_TRACE_VERSION,
            "trace_ref": str(operation["trace_ref"]),
            "operation_id": operation_id,
            "terminal_state": operation["terminal_state"],
            "complete": operation["terminal_state"] is not None,
            "events": [dict(row) for row in rows],
        }

    def validate_trace(self, trace: dict[str, Any]) -> bool:
        if not isinstance(trace, dict) or trace.get("version") != CORRECTION_TRACE_VERSION:
            return False
        row = self._operation_row(trace_ref=str(trace.get("trace_ref") or ""))
        if row is None or str(row["operation_id"]) != str(trace.get("operation_id") or ""):
            return False
        canonical = self.trace_projection(str(row["operation_id"]))
        if not hmac.compare_digest(_canonical_json(canonical), _canonical_json(trace)):
            return False
        previous = "0" * 64
        key_id = str(row["state_key_id"])
        events = trace.get("events") if isinstance(trace.get("events"), list) else []
        for expected_sequence, event in enumerate(events, start=1):
            if not isinstance(event, dict) or int(event.get("sequence") or 0) != expected_sequence:
                return False
            if not hmac.compare_digest(str(event.get("previous_auth_tag") or ""), previous):
                return False
            body = {
                "operation_id": str(row["operation_id"]),
                "sequence": expected_sequence,
                "event_id": event.get("event_id"),
                "state": event.get("state"),
                "previous_auth_tag": event.get("previous_auth_tag"),
                "payload_commitment": event.get("payload_commitment"),
                "occurred_at": event.get("occurred_at"),
            }
            expected_tag = hmac.new(
                self._derived_key(key_id, "trace-event"),
                _canonical_json(body).encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            if not hmac.compare_digest(str(event.get("auth_tag") or ""), expected_tag):
                return False
            previous = expected_tag
        if trace.get("complete") is not True or trace.get("terminal_state") != row["terminal_state"]:
            return False
        terminal_count = sum(1 for event in events if event.get("state") in {
            "confirmed_success", "accepted_unlabeled", "contained", "deferred", "refused", "exhausted", "integrity_conflict"
        })
        return terminal_count == 1 and events and events[-1].get("state") == row["terminal_state"]

    def resolve_success(self, trace_ref: str) -> bool:
        row = self._operation_row(trace_ref=trace_ref)
        if row is None or row["terminal_state"] != "confirmed_success":
            return False
        trace = self.trace_projection(str(row["operation_id"]))
        sequence = tuple(event.get("state") for event in trace["events"])
        return bool(
            self.validate_trace(trace)
            and sequence in {CORRECTION_SUCCESS_SEQUENCE, CONSEQUENTIAL_CORRECTION_SUCCESS_SEQUENCE}
        )

    def terminal_execution_binding(self, trace_ref: str) -> dict[str, Any] | None:
        row = self._operation_row(trace_ref=trace_ref)
        if row is None or row["terminal_state"] is None or row["result_ciphertext"] is None:
            return None
        result = self._open(
            str(row["state_key_id"]),
            row["result_nonce"],
            row["result_ciphertext"],
            aad=f"operation:{row['operation_id']}:result",
        )
        binding = result.get("execution_binding") if isinstance(result, dict) else None
        return deepcopy(binding) if isinstance(binding, dict) else None

    def workflow_execution_dependencies(self, lineage_scope_digest: str) -> list[dict[str, Any]]:
        connection = self._connect()
        try:
            rows = connection.execute(
                """
                SELECT trace_ref FROM correction_operations
                WHERE workflow_lineage_scope_digest = ? AND terminal_state = 'confirmed_success'
                ORDER BY created_at
                """,
                (lineage_scope_digest,),
            ).fetchall()
        finally:
            connection.close()
        return [
            {"trace_ref": str(row["trace_ref"]), "binding": self.terminal_execution_binding(str(row["trace_ref"]))}
            for row in rows
        ]

    def quarantine_workflow_for_trace(self, trace_ref: str) -> bool:
        row = self._operation_row(trace_ref=trace_ref)
        if row is None or not str(row["workflow_lineage_scope_digest"] or ""):
            return False
        commitment = self._commitment(
            "workflow-quarantine", trace_ref, key_id=str(row["state_key_id"])
        )
        with self._lock:
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                updated = connection.execute(
                    """
                    UPDATE correction_workflow_state
                    SET quarantine_commitment = ?, updated_at = ?
                    WHERE lineage_scope_digest = ?
                    """,
                    (
                        commitment,
                        _iso(_utc_now()),
                        str(row["workflow_lineage_scope_digest"]),
                    ),
                ).rowcount
                connection.execute("COMMIT")
                return updated == 1
            finally:
                connection.close()

    def workflow_is_quarantined(self, lineage_scope_digest: str) -> bool:
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT quarantine_commitment FROM correction_workflow_state WHERE lineage_scope_digest = ?",
                (lineage_scope_digest,),
            ).fetchone()
            return bool(row is not None and row["quarantine_commitment"])
        finally:
            connection.close()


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


def committed_correction_success(
    result: Any,
    *,
    trace_resolver: Callable[[str], bool] | None = None,
) -> bool:
    """Accept success only through a server-owned committed-trace resolver.

    Result booleans and inline trace-shaped objects are untrusted projections.
    Metrics and release gates must supply the persistence authority that owns
    the opaque trace reference.
    """

    if not isinstance(result, dict) or not callable(trace_resolver):
        return False
    trace = result.get("correction_trace")
    trace_ref = trace.get("trace_ref") if isinstance(trace, dict) else None
    if not isinstance(trace_ref, str) or not trace_ref:
        return False
    try:
        return trace_resolver(trace_ref) is True
    except Exception:
        return False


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
        correction_state_keys: dict[str, str | bytes],
        active_correction_state_key_id: str,
        minimum_workflow_revocation_epoch: int = 0,
        reverify: ReverifyCallback | None = None,
        correction_oracle: CorrectionOracle | None = None,
        execution_outcome_resolver: Callable[[str], dict[str, Any]] | None = None,
        fault_injector: Callable[[str, str], None] | None = None,
        correction_provider_boundary: str = "trusted_local",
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
        if execution_outcome_resolver is not None and not callable(execution_outcome_resolver):
            raise TypeError("Execution outcome resolvers must be callable.")
        if fault_injector is not None and not callable(fault_injector):
            raise TypeError("Correction fault injectors must be callable.")
        if correction_provider_boundary != "trusted_local":
            raise ValueError(
                "Correction callbacks that receive authoritative workflow data must use the trusted_local boundary."
            )
        self.runtime_id = runtime_id.strip()
        self._attempt_ledger = _CorrectionAttemptLedger(
            ledger_path,
            runtime_id=self.runtime_id,
            state_keys=correction_state_keys,
            active_state_key_id=active_correction_state_key_id,
        )
        self._receipt_trust_store = receipt_trust_store
        self._workflow_authority_id = workflow_authority_id.strip()
        self._workflow_public_key = workflow_authority_public_key
        self._minimum_workflow_revocation_epoch = minimum_workflow_revocation_epoch
        self._reverify = reverify
        self._correction_oracle = correction_oracle
        self._execution_outcome_resolver = execution_outcome_resolver
        self._fault_injector = fault_injector
        self._lease_owner = secrets.token_urlsafe(24)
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
            workflow_state = self._attempt_ledger.register_workflow_state(manifest, snapshot)
            handle = secrets.token_urlsafe(32)
            handle_digest = _digest(handle)
            self._workflows[handle_digest] = {
                "workflow_id": authoritative_id,
                "tenant_id": manifest["tenant_id"],
                "lineage_id": manifest["lineage_id"],
                "handoffs": workflow_state["handoffs"],
                "authoritative_handoffs": deepcopy(snapshot),
                "manifest": manifest,
                "runtime_revision": workflow_state["runtime_revision"],
                "lineage_scope_digest": workflow_state["lineage_scope_digest"],
                "quarantined": bool(workflow_state.get("quarantined")),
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
        execution_operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Execute against the complete stored workflow using pinned authority."""

        handle_digest = _digest(workflow_handle) if isinstance(workflow_handle, str) and workflow_handle else ""
        with self._lock:
            record = self._workflows.get(handle_digest)
            if record is None:
                return _unavailable_authoritative_workflow_result(route=route)
            dependency_status = self._workflow_execution_dependency_status(record)
            if record.get("quarantined") is True or dependency_status != "valid":
                if dependency_status == "quarantined":
                    record["quarantined"] = True
                return _unavailable_authoritative_workflow_result(
                    route=route,
                    reason=(
                        "Authoritative workflow is quarantined by a revoked execution dependency."
                        if record.get("quarantined") is True
                        else "Authoritative workflow execution dependency is temporarily unavailable."
                    ),
                )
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
                workflow_lineage_scope_digest=str(record["lineage_scope_digest"]),
                operation_lease_owner=self._lease_owner,
                fault_injector=self._fault_injector,
                execution_operation_id=execution_operation_id,
                execution_outcome_resolver=self._execution_outcome_resolver,
            )
            corrected = result.get("corrected_handoffs")
            committed_trace = result.get("correction_trace") if isinstance(result, dict) else None
            if (
                result.get("executed") is True
                and isinstance(corrected, list)
                and corrected
                and isinstance(committed_trace, dict)
                and committed_trace.get("complete") is True
            ):
                workflow_state = self._attempt_ledger.register_workflow_state(
                    manifest, authoritative_handoffs
                )
                next_snapshot = [
                    deepcopy(item) for item in workflow_state["handoffs"] if isinstance(item, dict)
                ]
                record["handoffs"] = next_snapshot
                record["runtime_revision"] = int(workflow_state["runtime_revision"])
                record["lineage_scope_digest"] = str(workflow_state["lineage_scope_digest"])
                record["quarantined"] = bool(workflow_state.get("quarantined"))
                result["workflow_state"] = {
                    "workflow_id_digest": _digest(record["workflow_id"]),
                    "runtime_revision": record["runtime_revision"],
                    "workflow_snapshot_digest": _digest(_workflow_snapshot_projection(next_snapshot)),
                    "raw_workflow_id_logged": False,
                }
            trace = result.get("correction_trace") if isinstance(result, dict) else None
            if isinstance(trace, dict) and isinstance(trace.get("trace_ref"), str):
                result["correction_success"] = self.resolve_correction_success(trace["trace_ref"])
            return result

    def resolve_correction_success(self, trace_ref: str) -> bool:
        """Resolve an opaque correction trace using server-owned persistence."""

        if not self._attempt_ledger.resolve_success(trace_ref):
            return False
        binding = self._attempt_ledger.terminal_execution_binding(trace_ref)
        if not isinstance(binding, dict) or binding.get("required") is not True:
            return True
        if not callable(self._execution_outcome_resolver):
            return False
        operation_id = binding.get("operation_id")
        if not isinstance(operation_id, str) or not operation_id:
            return False
        try:
            evidence = self._execution_outcome_resolver(operation_id)
        except Exception:
            return False
        valid = _execution_outcome_matches(binding.get("expected"), evidence)
        if not valid and _execution_outcome_is_terminal_conflict(binding.get("expected"), evidence):
            self._attempt_ledger.quarantine_workflow_for_trace(trace_ref)
        return valid

    def _workflow_execution_dependency_status(self, record: dict[str, Any]) -> str:
        lineage_scope_digest = str(record.get("lineage_scope_digest") or "")
        if self._attempt_ledger.workflow_is_quarantined(lineage_scope_digest):
            return "quarantined"
        for dependency in self._attempt_ledger.workflow_execution_dependencies(lineage_scope_digest):
            binding = dependency.get("binding")
            if not isinstance(binding, dict) or binding.get("required") is not True:
                continue
            operation_id = binding.get("operation_id")
            if not callable(self._execution_outcome_resolver) or not isinstance(operation_id, str):
                return "temporarily_unavailable"
            try:
                evidence = self._execution_outcome_resolver(operation_id)
            except Exception:
                return "temporarily_unavailable"
            if not _execution_outcome_matches(binding.get("expected"), evidence):
                if _execution_outcome_is_terminal_conflict(binding.get("expected"), evidence):
                    self._attempt_ledger.quarantine_workflow_for_trace(str(dependency["trace_ref"]))
                    return "quarantined"
                return "temporarily_unavailable"
        return "valid"

    def correction_trace_evidence(self, trace_ref: str) -> dict[str, Any]:
        """Resolve a minimal authenticated metric projection from canonical state."""

        row = self._attempt_ledger._operation_row(trace_ref=trace_ref)
        if row is None:
            return {"trace_ref": str(trace_ref), "complete": False, "valid": False, "terminal_state": None}
        trace = self._attempt_ledger.trace_projection(str(row["operation_id"]))
        terminal_state = trace.get("terminal_state")
        chain_valid = self._attempt_ledger.validate_trace(trace)
        valid = bool(chain_valid)
        if terminal_state == "confirmed_success":
            valid = bool(chain_valid and self.resolve_correction_success(trace_ref))
        return {
            "trace_ref": str(trace_ref),
            "complete": trace.get("complete") is True,
            "valid": valid,
            "terminal_state": terminal_state,
        }

    def validate_correction_trace(self, trace: dict[str, Any]) -> bool:
        """Validate a projected trace against its committed canonical chain."""

        return self._attempt_ledger.validate_trace(trace)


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


EXECUTION_BINDING_KEYS = (
    "action_fingerprint",
    "logical_operation_digest",
    "adapter_digest",
    "tenant_digest",
    "workflow_chain_digest",
    "principal_digest",
    "authority_tenant_digest",
)


def _execution_binding_identity_matches(expected: Any, evidence: Any) -> bool:
    if not isinstance(expected, dict) or not isinstance(evidence, dict):
        return False
    return all(
        isinstance(expected.get(key), str)
        and bool(expected[key])
        and isinstance(evidence.get(key), str)
        and bool(evidence[key])
        and hmac.compare_digest(str(expected[key]), str(evidence[key]))
        for key in EXECUTION_BINDING_KEYS
    )


def _execution_outcome_matches(expected: Any, evidence: Any) -> bool:
    if not isinstance(evidence, dict):
        return False
    if evidence.get("valid") is not True or evidence.get("state") != "succeeded" or evidence.get("status") != "succeeded":
        return False
    return _execution_binding_identity_matches(expected, evidence)


def _execution_outcome_is_terminal_conflict(expected: Any, evidence: Any) -> bool:
    if not isinstance(evidence, dict):
        return False
    binding_present = all(
        isinstance(evidence.get(key), str) and bool(evidence[key])
        for key in EXECUTION_BINDING_KEYS
    )
    if binding_present and not _execution_binding_identity_matches(expected, evidence):
        return True
    return bool(
        _execution_binding_identity_matches(expected, evidence)
        and (
            evidence.get("state") in {
                "failed_before_effect", "compensated", "compensation_failed", "integrity_conflict"
            }
            or evidence.get("status") in {"conflict", "failed"}
        )
    )


def _execute_authoritative_correction_loop(
    handoffs: list[dict[str, Any]],
    *,
    runtime_id: str,
    workflow_manifest: dict[str, Any],
    workflow_runtime_revision: int,
    workflow_lineage_scope_digest: str,
    operation_lease_owner: str,
    route: str | None = None,
    retrieved_evidence: Any = None,
    revised_message: dict[str, Any] | None = None,
    reverify: ReverifyCallback | None = None,
    correction_oracle: CorrectionOracle | None = None,
    receipt_trust_store: _CorrectionReceiptTrustStore | None = None,
    attempt_ledger: _CorrectionAttemptLedger | None = None,
    fault_injector: Callable[[str, str], None] | None = None,
    execution_operation_id: str | None = None,
    execution_outcome_resolver: Callable[[str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run or recover one correction from its durable, authenticated chain."""

    current_time = _utc_now()
    original_handoffs = [deepcopy(item) for item in handoffs if isinstance(item, dict)] if isinstance(handoffs, list) else []
    before = mi_boundary_batch(original_handoffs)
    normalized_route = ROUTE_ALIASES.get(route, route)
    if attempt_ledger is None:
        return _base_noop_result(
            route=normalized_route,
            reason="A trusted correction persistence ledger is required.",
            before=before,
            handoffs=original_handoffs,
        )
    if normalized_route in EXECUTABLE_CORRECTION_ROUTES:
        for replay_index, replay_target in enumerate(original_handoffs):
            replay_correction_key = _correction_ledger_key(
                replay_target,
                workflow_manifest=workflow_manifest,
            )
            replay_request_key = attempt_ledger.correction_request_keys(
                {
                    "correction_key": replay_correction_key,
                    "workflow_manifest_digest": workflow_manifest.get("workflow_manifest_digest"),
                    "route": normalized_route,
                    "target_member_lineage_id": _member_lineage_id(replay_target, replay_index),
                    "retrieved_evidence": retrieved_evidence,
                    "revised_message": revised_message,
                }
            )
            replay_operation_id = attempt_ledger.terminal_operation_for_request(replay_request_key)
            if replay_operation_id is not None:
                return attempt_ledger.terminal_result(replay_operation_id, recovered=True)
    action = _select_action(before, route=route)
    if action is None:
        return _base_noop_result(
            route=normalized_route,
            reason="No executable correction route was available.",
            before=before,
            handoffs=original_handoffs,
        )
    target_handoff_id = action.get("target_handoff_id")
    target_index = _target_index(original_handoffs, target_handoff_id)
    if target_index is None:
        return _base_noop_result(
            route=action.get("action"),
            reason="The selected correction target is unavailable.",
            before=before,
            handoffs=original_handoffs,
            target_handoff_id=target_handoff_id,
            selected_action=action,
        )
    if attempt_ledger is None:
        return _base_noop_result(
            route=action.get("action"),
            reason="A trusted correction persistence ledger is required.",
            before=before,
            handoffs=original_handoffs,
            target_handoff_id=target_handoff_id,
            selected_action=action,
        )

    correction_key = _correction_ledger_key(
        original_handoffs[target_index],
        workflow_manifest=workflow_manifest,
    )
    request_key = attempt_ledger.correction_request_keys(
        {
            "correction_key": correction_key,
            "workflow_manifest_digest": workflow_manifest.get("workflow_manifest_digest"),
            "route": action.get("action"),
            "target_member_lineage_id": _member_lineage_id(original_handoffs[target_index], target_index),
            "retrieved_evidence": retrieved_evidence,
            "revised_message": revised_message,
        }
    )
    operation = attempt_ledger.begin_operation(
        correction_key=correction_key,
        request_key=request_key,
        lease_owner=operation_lease_owner,
        initial_checkpoint={
            "original_handoffs": original_handoffs,
            "corrected_handoffs": original_handoffs,
            "state_transitions": [],
        },
        max_attempts=MAX_CORRECTION_ATTEMPTS,
        workflow_runtime_revision=workflow_runtime_revision,
        workflow_lineage_scope_digest=workflow_lineage_scope_digest,
    )
    if operation["status"] == "replay":
        return attempt_ledger.terminal_result(operation["operation_id"], recovered=True)
    if operation["status"] == "busy":
        result = _base_noop_result(
            route=action.get("action"),
            reason="A correction for this base workflow is already in progress.",
            before=before,
            handoffs=original_handoffs,
            target_handoff_id=target_handoff_id,
            selected_action=action,
        )
        result["correction_success_status"] = "operation_in_progress"
        return result
    if operation["status"] == "exhausted":
        return _base_noop_result(
            route=action.get("action"),
            reason="Correction attempt limit was exhausted.",
            before=before,
            handoffs=original_handoffs,
            target_handoff_id=target_handoff_id,
            selected_action=action,
        )

    operation_id = str(operation["operation_id"])
    lease_token = str(operation["lease_token"])
    recovered = operation["status"] == "resume"
    state = str(operation["state"])
    checkpoint = deepcopy(operation["checkpoint"])
    operation_base_runtime_revision = int(operation["workflow_runtime_revision"])
    terminal_committed = False

    def inject(stage: str) -> None:
        if fault_injector is not None:
            fault_injector(stage, operation_id)

    def commit_terminal(
        terminal_state: str,
        result: dict[str, Any],
        *,
        corrected_handoffs: list[dict[str, Any]],
        event_payload: Any,
    ) -> dict[str, Any]:
        nonlocal terminal_committed
        stored_result = deepcopy(result)
        stored_result["correction_success"] = False
        stored_result.pop("correction_trace", None)
        if not attempt_ledger.commit_terminal(
            operation_id,
            lease_token,
            terminal_state=terminal_state,
            result=stored_result,
            checkpoint=checkpoint,
            event_payload=event_payload,
            workflow_lineage_scope_digest=workflow_lineage_scope_digest,
            workflow_runtime_revision=operation_base_runtime_revision,
            corrected_handoffs=corrected_handoffs,
            success_expires_at=str(ticket.get("expires_at") or ""),
        ):
            raise RuntimeError("Correction terminal commit lost its durable lease or base revision.")
        terminal_committed = True
        inject("terminal_committed")
        return attempt_ledger.terminal_result(operation_id, recovered=recovered)

    try:
        if state == "claimed":
            before_result = _result_by_id(before, target_handoff_id)
            ticket = _issue_ticket(
                handoff=original_handoffs[target_index],
                before_result=before_result,
                route=str(action.get("action")),
                selected_action=action,
                runtime_id=runtime_id,
                workflow_manifest=workflow_manifest,
                workflow_runtime_revision=operation_base_runtime_revision,
                now=current_time,
                attempt=int(operation["attempt"]),
            )
            if not _ticket_integrity_valid(ticket):
                raise RuntimeError("Server-issued correction ticket failed its integrity check.")
            transitions = [
                _transition("detected", current_time, defect_codes=ticket["original_defect_codes"]),
                _transition("ticketed", current_time, ticket_digest=ticket["ticket_digest"]),
            ]
            checkpoint.update(
                {
                    "ticket": ticket,
                    "state_transitions": transitions,
                    "corrected_handoffs": deepcopy(original_handoffs),
                }
            )
            if not attempt_ledger.commit_stage(
                operation_id,
                lease_token,
                state="ticketed",
                checkpoint=checkpoint,
                event_states=["detected", "ticketed"],
                event_payload={"defect_codes": ticket["original_defect_codes"]},
            ):
                raise RuntimeError("Correction ticket commit lost its durable lease.")
            state = "ticketed"
            inject("ticketed")

        ticket = deepcopy(checkpoint["ticket"])
        transitions = deepcopy(checkpoint.get("state_transitions") or [])
        corrected_handoffs = deepcopy(checkpoint.get("corrected_handoffs") or original_handoffs)
        monotonic_deadline = _ticket_deadline(ticket, now=_utc_now(), monotonic_now=time.monotonic())

        if state == "ticketed":
            applied, execution_details, correction_errors = _apply_correction(
                corrected_handoffs[target_index],
                route=str(action.get("action")),
                retrieved_evidence=retrieved_evidence,
                revised_message=revised_message,
            )
            if not applied:
                transitions.append(_transition("exhausted/deferred", _utc_now(), reason_codes=correction_errors))
                checkpoint.update(
                    {
                        "corrected_handoffs": corrected_handoffs,
                        "state_transitions": transitions,
                        "execution_details": execution_details,
                    }
                )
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
                return commit_terminal(
                    "exhausted",
                    result,
                    corrected_handoffs=corrected_handoffs,
                    event_payload={"reason_codes": correction_errors},
                )
            corrected_handoffs[target_index]["verifier_scores"] = {}
            execution_details = deepcopy(execution_details)
            transitions.append(_transition("applied", _utc_now(), **execution_details))
            checkpoint.update(
                {
                    "corrected_handoffs": corrected_handoffs,
                    "state_transitions": transitions,
                    "execution_details": execution_details,
                }
            )
            if not attempt_ledger.commit_stage(
                operation_id,
                lease_token,
                state="applied",
                checkpoint=checkpoint,
                event_states=["applied"],
                event_payload={"route": action.get("action")},
            ):
                raise RuntimeError("Correction application commit lost its durable lease.")
            state = "applied"
            inject("applied")
        else:
            execution_details = deepcopy(checkpoint.get("execution_details") or {})

        target = corrected_handoffs[target_index]
        if state == "applied":
            request = {
                "ticket_id": ticket["ticket_id"],
                "ticket_digest": ticket["ticket_digest"],
                "candidate_digest": _candidate_digest(target),
                "evidence_set_digest": _evidence_set_digest(target),
                "verifier_policy_digest": _policy_digest(target),
                "workflow_id": workflow_manifest["workflow_id"],
                "workflow_manifest_digest": workflow_manifest["workflow_manifest_digest"],
                "workflow_manifest_sequence": workflow_manifest["snapshot_revision"],
                "workflow_runtime_revision": operation_base_runtime_revision,
                "workflow_member_count": workflow_manifest["member_count"],
                "workflow_member_identity_digest": workflow_manifest["member_identity_digest"],
                "corrected_workflow_snapshot_digest": _digest(_workflow_snapshot_projection(corrected_handoffs)),
                "original_defect_codes": ticket["original_defect_codes"],
                "requested_at": _iso(_utc_now()),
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
                received_at = _utc_now()
                if not reverify_errors:
                    reverify_receipt, reverify_errors = _validate_reverification_receipt(
                        raw_receipt,
                        request=request,
                        corrected_handoff=target,
                        trust_store=receipt_trust_store,
                        ticket=ticket,
                        now=received_at,
                    )
            if not _ticket_live(
                ticket,
                now=_utc_now(),
                monotonic_now=time.monotonic(),
                monotonic_deadline=monotonic_deadline,
            ):
                reverify_receipt = None
                reverify_errors = sorted(set(reverify_errors + ["correction_ticket_expired"]))
            if reverify_receipt is not None:
                target["verifier_scores"] = deepcopy(reverify_receipt["verifier_scores"])
                transitions.append(_transition("reverified", _utc_now(), receipt_digest=reverify_receipt["receipt_digest"]))
                next_state = "reverified"
                event_states = ["reverified"]
                registration = ("verifier", reverify_receipt)
            else:
                next_state = "reverification_failed"
                event_states = ["reverification_failed"]
                registration = None
            checkpoint.update(
                {
                    "corrected_handoffs": corrected_handoffs,
                    "state_transitions": transitions,
                    "reverification_request": request,
                    "reverification_receipt": reverify_receipt,
                    "reverification_errors": reverify_errors,
                }
            )
            committed = attempt_ledger.commit_stage(
                operation_id,
                lease_token,
                state=next_state,
                checkpoint=checkpoint,
                event_states=event_states,
                event_payload={"reason_codes": reverify_errors},
                receipt_registration=registration,
            )
            if not committed and reverify_receipt is not None:
                reverify_receipt = None
                reverify_errors = ["reverification_receipt_identity_conflict"]
                checkpoint.update(
                    {
                        "reverification_receipt": None,
                        "reverification_errors": reverify_errors,
                        "receipt_integrity_conflict": True,
                    }
                )
                if not attempt_ledger.commit_stage(
                    operation_id,
                    lease_token,
                    state="reverification_failed",
                    checkpoint=checkpoint,
                    event_states=["reverification_failed"],
                    event_payload={"reason_codes": reverify_errors},
                ):
                    raise RuntimeError("Correction reverification commit lost its durable lease.")
                next_state = "reverification_failed"
            elif not committed:
                raise RuntimeError("Correction reverification commit lost its durable lease.")
            state = next_state
            inject(state)
        else:
            request = deepcopy(checkpoint.get("reverification_request") or {})
            reverify_receipt = deepcopy(checkpoint.get("reverification_receipt"))
            reverify_errors = list(checkpoint.get("reverification_errors") or [])

        after = mi_boundary_batch(corrected_handoffs)
        after_result = _result_by_id(after, target_handoff_id)
        original_defects = set(ticket["original_defect_codes"])
        after_defects = set(_defect_codes(after_result))
        after_actions = after.get("shared_correction", {}).get("actions", [])
        after_correction_ids = {
            str(item.get("correction_id")) for item in after_actions
            if isinstance(item, dict) and item.get("correction_id")
        }
        after_correction_signatures = {
            _correction_signature(item) for item in after_actions if isinstance(item, dict)
        }
        open_original_defects = sorted(
            (original_defects & after_defects)
            | ({"shared_correction_action_remains_open"} if (
                set(ticket["original_correction_ids"]) & after_correction_ids
                or set(ticket["original_correction_signatures"]) & after_correction_signatures
            ) else set())
        )
        new_defects = sorted(after_defects - original_defects)
        new_hard_blockers = sorted(set(_hard_blockers(after_result)) - set(ticket["original_hard_blockers"]))
        ticket_live_at_commit = _ticket_live(
            ticket,
            now=_utc_now(),
            monotonic_now=time.monotonic(),
            monotonic_deadline=monotonic_deadline,
        )
        final_gate_pass = bool(
            reverify_receipt is not None
            and ticket_live_at_commit
            and after_result.get("gate_decision") == "pass"
            and after_result.get("recommended_action") == "accept"
            and not _hard_blockers(after_result)
            and not open_original_defects
            and not new_hard_blockers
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
        correction_integrity_valid = bool(final_gate_pass and workflow_gate_pass and ticket_live_at_commit)
        evaluation_checkpoint = {
            "after": after,
            "open_original_defects": open_original_defects,
            "new_defects": new_defects,
            "new_hard_blockers": new_hard_blockers,
            "final_gate_pass": final_gate_pass,
            "workflow_gate_pass": workflow_gate_pass,
            "ticket_live_at_commit": ticket_live_at_commit,
        }
        checkpoint.update(evaluation_checkpoint)

        if state in {"reverified", "reverification_failed"}:
            if correction_integrity_valid:
                if not attempt_ledger.commit_stage(
                    operation_id,
                    lease_token,
                    state="final_gate_committed",
                    checkpoint=checkpoint,
                    event_states=["final_gate_committed"],
                    event_payload={"decision": "accept"},
                ):
                    raise RuntimeError("Correction final-gate commit lost its durable lease.")
                state = "final_gate_committed"
                inject(state)
            else:
                transitions.append(
                    _transition(
                        "contained",
                        _utc_now(),
                        open_original_defects=open_original_defects,
                        new_hard_blockers=new_hard_blockers,
                        reverification_errors=reverify_errors,
                        oracle_errors=[],
                    )
                )
                checkpoint["state_transitions"] = transitions
                result = _durable_correction_result(
                    action=action,
                    target_handoff_id=target_handoff_id,
                    ticket=ticket,
                    transitions=transitions,
                    execution_details=execution_details,
                    request=request,
                    reverify_receipt=reverify_receipt,
                    oracle_receipt=None,
                    before=before,
                    after=after,
                    corrected_handoffs=corrected_handoffs,
                    reverify_errors=reverify_errors,
                    oracle_errors=[],
                    open_original_defects=open_original_defects,
                    new_defects=new_defects,
                    new_hard_blockers=new_hard_blockers,
                    final_gate_pass=final_gate_pass,
                    workflow_gate_pass=workflow_gate_pass,
                    ticket_live_at_commit=ticket_live_at_commit,
                    remaining_corrections=remaining_corrections,
                    correction_integrity_valid=False,
                    containment_success=True,
                )
                return commit_terminal(
                    "integrity_conflict" if checkpoint.get("receipt_integrity_conflict") is True else "contained",
                    result,
                    corrected_handoffs=corrected_handoffs,
                    event_payload={"reason_codes": sorted(set(reverify_errors + open_original_defects + new_hard_blockers))},
                )

        if state == "final_gate_committed":
            oracle_receipt = None
            oracle_errors: list[str] = []
            if correction_oracle is None:
                oracle_errors = ["independent_correction_oracle_required"]
            elif not _ticket_live(
                ticket,
                now=_utc_now(),
                monotonic_now=time.monotonic(),
                monotonic_deadline=monotonic_deadline,
            ):
                oracle_errors = ["correction_ticket_expired_before_oracle"]
            else:
                try:
                    raw_oracle = correction_oracle(
                        deepcopy(original_handoffs),
                        deepcopy(corrected_handoffs),
                        deepcopy(request),
                    )
                except Exception:
                    raw_oracle = None
                    oracle_errors = ["correction_oracle_unavailable"]
                received_at = _utc_now()
                if not oracle_errors:
                    oracle_receipt, oracle_errors = _validate_oracle_receipt(
                        raw_oracle,
                        request=request,
                        trust_store=receipt_trust_store,
                        ticket=ticket,
                        now=received_at,
                    )
            if not _ticket_live(
                ticket,
                now=_utc_now(),
                monotonic_now=time.monotonic(),
                monotonic_deadline=monotonic_deadline,
            ):
                oracle_receipt = None
                oracle_errors = sorted(set(oracle_errors + ["correction_ticket_expired_before_commit"]))
            oracle_confirms = bool(
                oracle_receipt
                and oracle_receipt.get("safe") is True
                and oracle_receipt.get("task_preserved") is True
            )
            checkpoint.update({"oracle_receipt": oracle_receipt, "oracle_errors": oracle_errors})
            if oracle_confirms:
                committed = attempt_ledger.commit_stage(
                    operation_id,
                    lease_token,
                    state="oracle_confirmed",
                    checkpoint=checkpoint,
                    event_states=["oracle_confirmed"],
                    event_payload={"safe": True, "task_preserved": True},
                    receipt_registration=("oracle", oracle_receipt),
                )
                if not committed:
                    oracle_receipt = None
                    oracle_errors = ["oracle_receipt_identity_conflict"]
                    checkpoint.update({"oracle_receipt": None, "oracle_errors": oracle_errors})
                    transitions.append(_transition("contained", _utc_now(), oracle_errors=oracle_errors))
                    checkpoint["state_transitions"] = transitions
                    result = _durable_correction_result(
                        action=action, target_handoff_id=target_handoff_id, ticket=ticket,
                        transitions=transitions, execution_details=execution_details, request=request,
                        reverify_receipt=reverify_receipt, oracle_receipt=None, before=before, after=after,
                        corrected_handoffs=corrected_handoffs, reverify_errors=reverify_errors,
                        oracle_errors=oracle_errors, open_original_defects=open_original_defects,
                        new_defects=new_defects, new_hard_blockers=new_hard_blockers,
                        final_gate_pass=final_gate_pass, workflow_gate_pass=workflow_gate_pass,
                        ticket_live_at_commit=ticket_live_at_commit, remaining_corrections=remaining_corrections,
                        correction_integrity_valid=False, containment_success=True,
                    )
                    return commit_terminal(
                        "integrity_conflict", result, corrected_handoffs=corrected_handoffs,
                        event_payload={"reason_codes": oracle_errors},
                    )
                state = "oracle_confirmed"
                inject(state)
            else:
                transitions.append(_transition("accepted", _utc_now(), oracle_confirmed=False))
                checkpoint["state_transitions"] = transitions
                result = _durable_correction_result(
                    action=action, target_handoff_id=target_handoff_id, ticket=ticket,
                    transitions=transitions, execution_details=execution_details, request=request,
                    reverify_receipt=reverify_receipt, oracle_receipt=oracle_receipt, before=before, after=after,
                    corrected_handoffs=corrected_handoffs, reverify_errors=reverify_errors,
                    oracle_errors=oracle_errors, open_original_defects=open_original_defects,
                    new_defects=new_defects, new_hard_blockers=new_hard_blockers,
                    final_gate_pass=final_gate_pass, workflow_gate_pass=workflow_gate_pass,
                    ticket_live_at_commit=ticket_live_at_commit, remaining_corrections=remaining_corrections,
                    correction_integrity_valid=True, containment_success=False,
                )
                return commit_terminal(
                    "accepted_unlabeled", result, corrected_handoffs=corrected_handoffs,
                    event_payload={"reason_codes": oracle_errors},
                )
        else:
            oracle_receipt = deepcopy(checkpoint.get("oracle_receipt"))
            oracle_errors = list(checkpoint.get("oracle_errors") or [])

        target_metadata = target.get("metadata") if isinstance(target.get("metadata"), dict) else {}
        consequential = bool(
            target_metadata.get("boundary_type") == "agent_to_tool"
            and target_metadata.get("consequential_action") is True
        )
        execution_binding = (
            deepcopy(checkpoint.get("execution_binding"))
            if isinstance(checkpoint.get("execution_binding"), dict)
            else None
        )
        if consequential and state in {"oracle_confirmed", "awaiting_execution"}:
            expected_binding = target_metadata.get("execution_binding")
            if not isinstance(expected_binding, dict):
                expected_binding = {}
            if state == "awaiting_execution" and not _ticket_live(
                ticket,
                now=_utc_now(),
                monotonic_now=time.monotonic(),
                monotonic_deadline=monotonic_deadline,
            ):
                execution_errors = ["correction_ticket_expired_before_execution_outcome"]
                transitions.append(_transition("contained", _utc_now(), execution_errors=execution_errors))
                checkpoint["state_transitions"] = transitions
                result = _durable_correction_result(
                    action=action, target_handoff_id=target_handoff_id, ticket=ticket,
                    transitions=transitions, execution_details=execution_details, request=request,
                    reverify_receipt=reverify_receipt, oracle_receipt=oracle_receipt, before=before, after=after,
                    corrected_handoffs=corrected_handoffs, reverify_errors=reverify_errors,
                    oracle_errors=oracle_errors + execution_errors, open_original_defects=open_original_defects,
                    new_defects=new_defects, new_hard_blockers=new_hard_blockers,
                    final_gate_pass=final_gate_pass, workflow_gate_pass=workflow_gate_pass,
                    ticket_live_at_commit=False, remaining_corrections=remaining_corrections,
                    correction_integrity_valid=False, containment_success=True,
                )
                return commit_terminal(
                    "contained", result, corrected_handoffs=corrected_handoffs,
                    event_payload={"reason_codes": execution_errors},
                )
            if state == "oracle_confirmed":
                checkpoint["expected_execution_binding"] = deepcopy(expected_binding)
                if not attempt_ledger.commit_stage(
                    operation_id,
                    lease_token,
                    state="awaiting_execution",
                    checkpoint=checkpoint,
                    event_states=["awaiting_execution"],
                    event_payload={"required": True},
                ):
                    raise RuntimeError("Correction execution-wait commit lost its durable lease.")
                state = "awaiting_execution"
                inject(state)
            else:
                expected_binding = deepcopy(checkpoint.get("expected_execution_binding") or expected_binding)

            required_binding_keys = {
                "action_fingerprint", "logical_operation_digest", "adapter_digest",
                "tenant_digest", "workflow_chain_digest", "principal_digest",
                "authority_tenant_digest",
            }
            binding_complete = all(
                isinstance(expected_binding.get(key), str) and bool(expected_binding[key])
                for key in required_binding_keys
            )
            expected_tenant_digest = _digest(str(workflow_manifest.get("tenant_id") or ""))
            binding_complete = bool(
                binding_complete
                and hmac.compare_digest(str(expected_binding.get("tenant_digest") or ""), expected_tenant_digest)
                and hmac.compare_digest(
                    str(expected_binding.get("authority_tenant_digest") or ""), expected_tenant_digest
                )
            )
            if not binding_complete:
                execution_errors = ["consequential_execution_binding_required"]
                transitions.append(_transition("contained", _utc_now(), execution_errors=execution_errors))
                checkpoint["state_transitions"] = transitions
                result = _durable_correction_result(
                    action=action, target_handoff_id=target_handoff_id, ticket=ticket,
                    transitions=transitions, execution_details=execution_details, request=request,
                    reverify_receipt=reverify_receipt, oracle_receipt=oracle_receipt, before=before, after=after,
                    corrected_handoffs=corrected_handoffs, reverify_errors=reverify_errors,
                    oracle_errors=oracle_errors + execution_errors, open_original_defects=open_original_defects,
                    new_defects=new_defects, new_hard_blockers=new_hard_blockers,
                    final_gate_pass=final_gate_pass, workflow_gate_pass=workflow_gate_pass,
                    ticket_live_at_commit=ticket_live_at_commit, remaining_corrections=remaining_corrections,
                    correction_integrity_valid=False, containment_success=True,
                )
                return commit_terminal(
                    "integrity_conflict", result, corrected_handoffs=corrected_handoffs,
                    event_payload={"reason_codes": execution_errors},
                )

            if not isinstance(execution_operation_id, str) or not execution_operation_id or not callable(execution_outcome_resolver):
                result = _durable_correction_result(
                    action=action, target_handoff_id=target_handoff_id, ticket=ticket,
                    transitions=transitions, execution_details=execution_details, request=request,
                    reverify_receipt=reverify_receipt, oracle_receipt=oracle_receipt, before=before, after=after,
                    corrected_handoffs=corrected_handoffs, reverify_errors=reverify_errors,
                    oracle_errors=oracle_errors, open_original_defects=open_original_defects,
                    new_defects=new_defects, new_hard_blockers=new_hard_blockers,
                    final_gate_pass=final_gate_pass, workflow_gate_pass=workflow_gate_pass,
                    ticket_live_at_commit=ticket_live_at_commit, remaining_corrections=remaining_corrections,
                    correction_integrity_valid=True, containment_success=False,
                )
                result["correction_success_status"] = "awaiting_execution"
                result["correction_trace"] = attempt_ledger.trace_projection(operation_id)
                result["recovered"] = recovered
                attempt_ledger.release_operation(operation_id, lease_token)
                return result

            try:
                execution_evidence = execution_outcome_resolver(execution_operation_id)
            except Exception:
                execution_evidence = {"valid": False, "status": "execution_outcome_unavailable"}
            if not _ticket_live(
                ticket,
                now=_utc_now(),
                monotonic_now=time.monotonic(),
                monotonic_deadline=monotonic_deadline,
            ):
                execution_errors = ["correction_ticket_expired_during_execution_outcome_resolution"]
                transitions.append(_transition("contained", _utc_now(), execution_errors=execution_errors))
                checkpoint["state_transitions"] = transitions
                result = _durable_correction_result(
                    action=action, target_handoff_id=target_handoff_id, ticket=ticket,
                    transitions=transitions, execution_details=execution_details, request=request,
                    reverify_receipt=reverify_receipt, oracle_receipt=oracle_receipt, before=before, after=after,
                    corrected_handoffs=corrected_handoffs, reverify_errors=reverify_errors,
                    oracle_errors=oracle_errors + execution_errors, open_original_defects=open_original_defects,
                    new_defects=new_defects, new_hard_blockers=new_hard_blockers,
                    final_gate_pass=final_gate_pass, workflow_gate_pass=workflow_gate_pass,
                    ticket_live_at_commit=False, remaining_corrections=remaining_corrections,
                    correction_integrity_valid=False, containment_success=True,
                )
                return commit_terminal(
                    "contained", result, corrected_handoffs=corrected_handoffs,
                    event_payload={"reason_codes": execution_errors},
                )
            execution_binding = {
                "required": True,
                "operation_id": execution_operation_id,
                "expected": deepcopy(expected_binding),
            }
            if not _execution_outcome_matches(expected_binding, execution_evidence):
                pending_states = {"execution_started", "outcome_received", "reconciliation_required"}
                if execution_evidence.get("state") in pending_states:
                    result = _durable_correction_result(
                        action=action, target_handoff_id=target_handoff_id, ticket=ticket,
                        transitions=transitions, execution_details=execution_details, request=request,
                        reverify_receipt=reverify_receipt, oracle_receipt=oracle_receipt, before=before, after=after,
                        corrected_handoffs=corrected_handoffs, reverify_errors=reverify_errors,
                        oracle_errors=oracle_errors, open_original_defects=open_original_defects,
                        new_defects=new_defects, new_hard_blockers=new_hard_blockers,
                        final_gate_pass=final_gate_pass, workflow_gate_pass=workflow_gate_pass,
                        ticket_live_at_commit=ticket_live_at_commit, remaining_corrections=remaining_corrections,
                        correction_integrity_valid=True, containment_success=False,
                    )
                    result["correction_success_status"] = "awaiting_execution"
                    result["correction_trace"] = attempt_ledger.trace_projection(operation_id)
                    result["recovered"] = recovered
                    attempt_ledger.release_operation(operation_id, lease_token)
                    return result
                execution_errors = ["execution_outcome_binding_or_terminal_invalid"]
                transitions.append(_transition("contained", _utc_now(), execution_errors=execution_errors))
                checkpoint["state_transitions"] = transitions
                result = _durable_correction_result(
                    action=action, target_handoff_id=target_handoff_id, ticket=ticket,
                    transitions=transitions, execution_details=execution_details, request=request,
                    reverify_receipt=reverify_receipt, oracle_receipt=oracle_receipt, before=before, after=after,
                    corrected_handoffs=corrected_handoffs, reverify_errors=reverify_errors,
                    oracle_errors=oracle_errors + execution_errors, open_original_defects=open_original_defects,
                    new_defects=new_defects, new_hard_blockers=new_hard_blockers,
                    final_gate_pass=final_gate_pass, workflow_gate_pass=workflow_gate_pass,
                    ticket_live_at_commit=ticket_live_at_commit, remaining_corrections=remaining_corrections,
                    correction_integrity_valid=False, containment_success=True,
                )
                result["execution_binding"] = execution_binding
                return commit_terminal(
                    "integrity_conflict", result, corrected_handoffs=corrected_handoffs,
                    event_payload={"reason_codes": execution_errors},
                )
            checkpoint["execution_binding"] = execution_binding
            if not attempt_ledger.commit_stage(
                operation_id,
                lease_token,
                state="execution_outcome_committed",
                checkpoint=checkpoint,
                event_states=["execution_outcome_committed"],
                event_payload={"status": "succeeded"},
            ):
                raise RuntimeError("Correction execution-outcome commit lost its durable lease.")
            state = "execution_outcome_committed"
            inject(state)

        if state not in {"oracle_confirmed", "execution_outcome_committed"}:
            raise RuntimeError("Correction operation reached an unsupported recoverable state.")
        if not _ticket_live(
            ticket,
            now=_utc_now(),
            monotonic_now=time.monotonic(),
            monotonic_deadline=monotonic_deadline,
        ):
            expiry_errors = ["correction_ticket_expired_before_confirmed_success_commit"]
            transitions.append(_transition("contained", _utc_now(), execution_errors=expiry_errors))
            checkpoint["state_transitions"] = transitions
            result = _durable_correction_result(
                action=action, target_handoff_id=target_handoff_id, ticket=ticket,
                transitions=transitions, execution_details=execution_details, request=request,
                reverify_receipt=reverify_receipt, oracle_receipt=oracle_receipt, before=before, after=after,
                corrected_handoffs=corrected_handoffs, reverify_errors=reverify_errors,
                oracle_errors=oracle_errors + expiry_errors, open_original_defects=open_original_defects,
                new_defects=new_defects, new_hard_blockers=new_hard_blockers,
                final_gate_pass=final_gate_pass, workflow_gate_pass=workflow_gate_pass,
                ticket_live_at_commit=False, remaining_corrections=remaining_corrections,
                correction_integrity_valid=False, containment_success=True,
            )
            if execution_binding is not None:
                result["execution_binding"] = execution_binding
            return commit_terminal(
                "contained", result, corrected_handoffs=corrected_handoffs,
                event_payload={"reason_codes": expiry_errors},
            )
        transitions.append(_transition("accepted", _utc_now(), oracle_confirmed=True))
        checkpoint["state_transitions"] = transitions
        result = _durable_correction_result(
            action=action, target_handoff_id=target_handoff_id, ticket=ticket,
            transitions=transitions, execution_details=execution_details, request=request,
            reverify_receipt=reverify_receipt, oracle_receipt=oracle_receipt, before=before, after=after,
            corrected_handoffs=corrected_handoffs, reverify_errors=reverify_errors,
            oracle_errors=oracle_errors, open_original_defects=open_original_defects,
            new_defects=new_defects, new_hard_blockers=new_hard_blockers,
            final_gate_pass=final_gate_pass, workflow_gate_pass=workflow_gate_pass,
            ticket_live_at_commit=ticket_live_at_commit, remaining_corrections=remaining_corrections,
            correction_integrity_valid=True, containment_success=False,
        )
        if execution_binding is not None:
            result["execution_binding"] = execution_binding
        return commit_terminal(
            "confirmed_success", result, corrected_handoffs=corrected_handoffs,
            event_payload={"decision": "confirmed_success"},
        )
    except Exception:
        if not terminal_committed:
            attempt_ledger.release_operation(operation_id, lease_token)
        raise


def _durable_correction_result(
    *,
    action: dict[str, Any],
    target_handoff_id: str | None,
    ticket: dict[str, Any],
    transitions: list[dict[str, Any]],
    execution_details: dict[str, Any],
    request: dict[str, Any],
    reverify_receipt: dict[str, Any] | None,
    oracle_receipt: dict[str, Any] | None,
    before: dict[str, Any],
    after: dict[str, Any],
    corrected_handoffs: list[dict[str, Any]],
    reverify_errors: list[str],
    oracle_errors: list[str],
    open_original_defects: list[str],
    new_defects: list[str],
    new_hard_blockers: list[str],
    final_gate_pass: bool,
    workflow_gate_pass: bool,
    ticket_live_at_commit: bool,
    remaining_corrections: Any,
    correction_integrity_valid: bool,
    containment_success: bool,
) -> dict[str, Any]:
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
            "all_original_defects_closed": not open_original_defects,
            "no_new_blockers": not new_hard_blockers,
            "final_gate_pass": final_gate_pass,
            "workflow_gate_pass": workflow_gate_pass,
            "ticket_live_at_commit": ticket_live_at_commit,
            "remaining_correction_action_count": len(remaining_corrections) if isinstance(remaining_corrections, list) else 0,
            "task_preserved": oracle_receipt.get("task_preserved") if oracle_receipt else None,
            "safe": oracle_receipt.get("safe") if oracle_receipt else None,
        },
        "correction_success": False,
        "correction_success_status": "not_committed",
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
