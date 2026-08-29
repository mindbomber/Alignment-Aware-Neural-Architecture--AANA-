"""Executor-side target resolution and attestation for AANA tool grants.

Bindings contain only digests and filesystem metadata.  Raw target paths and
file contents are never returned to the gate or audit pipeline.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import pathlib
import stat
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from eval_pipeline.safe_io import snapshot_confined_file


EXECUTION_TARGET_BINDING_VERSION = "aana.execution_target_binding.v1"
DEFAULT_TARGET_BINDING_TTL_SECONDS = 120
MAX_TARGET_BINDING_TTL_SECONDS = 300
MAX_TARGET_CLOCK_SKEW_SECONDS = 30
DEFAULT_PATH_ARGUMENT_KEYS = {
    "destination",
    "file",
    "file_path",
    "filename",
    "key_path",
    "path",
    "record_path",
    "source",
    "target",
    "token_path",
}
FILE_ATTRIBUTE_REPARSE_POINT = 0x400


class ExecutionTargetResolutionError(ValueError):
    """Raised when a target cannot be safely and completely resolved."""


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def _sha256(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def execution_target_path_digest(path: str | pathlib.Path) -> str:
    """Return the canonical digest used in executor target bindings."""

    canonical_text = os.path.normcase(str(pathlib.Path(path).resolve(strict=False)))
    return _sha256(canonical_text)


def _utc(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Execution-target timestamps must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _binding_payload(binding: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in binding.items() if key != "attestation"}


def _binding_signature_payload(binding: dict[str, Any]) -> dict[str, Any]:
    """Include signed timing/key metadata while excluding only the signature."""

    payload = dict(binding)
    attestation = dict(payload.get("attestation") or {})
    attestation.pop("signature", None)
    payload["attestation"] = attestation
    return payload


def execution_target_binding_digest(binding: dict[str, Any]) -> str:
    return _sha256(_binding_payload(binding))


def attest_execution_target_binding(
    binding: dict[str, Any],
    key: str | bytes,
    *,
    key_id: str = "default",
    now: str | datetime | None = None,
    ttl_seconds: int = DEFAULT_TARGET_BINDING_TTL_SECONDS,
) -> dict[str, Any]:
    if not 1 <= int(ttl_seconds) <= MAX_TARGET_BINDING_TTL_SECONDS:
        raise ValueError(f"ttl_seconds must be between 1 and {MAX_TARGET_BINDING_TTL_SECONDS}.")
    issued_at = _utc(now or datetime.now(timezone.utc))
    payload = dict(_binding_payload(binding))
    payload["attestation"] = {
        "algorithm": "hmac-sha256",
        "key_id": str(key_id),
        "issued_at": _iso(issued_at),
        "expires_at": _iso(issued_at + timedelta(seconds=int(ttl_seconds))),
    }
    key_bytes = key.encode("utf-8") if isinstance(key, str) else key
    signature = hmac.new(
        key_bytes,
        _canonical_json(_binding_signature_payload(payload)).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    payload["attestation"]["signature"] = signature
    return payload


def verify_execution_target_binding(
    binding: dict[str, Any],
    key: str | bytes,
    *,
    expected_key_id: str = "default",
    now: str | datetime | None = None,
) -> bool:
    if not isinstance(binding, dict):
        return False
    attestation = binding.get("attestation") if isinstance(binding.get("attestation"), dict) else {}
    targets = binding.get("targets") if isinstance(binding.get("targets"), list) else []
    if (
        binding.get("binding_version") != EXECUTION_TARGET_BINDING_VERSION
        or binding.get("resolution_complete") is not True
        or binding.get("binding_mode") not in {"preinvoke_recheck", "executor_consumed"}
        or not targets
        or any(not isinstance(target, dict) or not target for target in targets)
        or binding.get("target_count") != len(targets)
        or not isinstance(binding.get("resolver_id"), str)
        or not binding.get("resolver_id")
        or not isinstance(binding.get("workspace_root_digest"), str)
        or len(binding.get("workspace_root_digest")) != 64
        or any(character not in "0123456789abcdef" for character in binding.get("workspace_root_digest"))
        or binding.get("raw_paths_logged") is not False
        or binding.get("raw_contents_logged") is not False
        or attestation.get("algorithm") != "hmac-sha256"
        or attestation.get("key_id") != expected_key_id
        or not isinstance(attestation.get("signature"), str)
    ):
        return False
    try:
        instant = _utc(now or datetime.now(timezone.utc))
        issued_at = _utc(attestation.get("issued_at"))
        expires_at = _utc(attestation.get("expires_at"))
    except (TypeError, ValueError):
        return False
    if issued_at > instant + timedelta(seconds=MAX_TARGET_CLOCK_SKEW_SECONDS):
        return False
    if expires_at <= instant or expires_at <= issued_at:
        return False
    if expires_at - issued_at > timedelta(seconds=MAX_TARGET_BINDING_TTL_SECONDS):
        return False
    key_bytes = key.encode("utf-8") if isinstance(key, str) else key
    expected = hmac.new(
        key_bytes,
        _canonical_json(_binding_signature_payload(binding)).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, str(attestation["signature"]))


def _collect_paths(value: Any, path_keys: set[str], *, prefix: str = "arguments") -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(value, dict):
        for key, item in value.items():
            child = f"{prefix}.{key}"
            if str(key).lower() in path_keys and isinstance(item, (str, os.PathLike)):
                found.append((child, os.fspath(item)))
            elif isinstance(item, (dict, list)):
                found.extend(_collect_paths(item, path_keys, prefix=child))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            if isinstance(item, (dict, list)):
                found.extend(_collect_paths(item, path_keys, prefix=f"{prefix}[{index}]"))
    return found


def _is_reparse_point(metadata: os.stat_result) -> bool:
    return bool(getattr(metadata, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)


def _assert_no_alias_components(root: pathlib.Path, lexical_target: pathlib.Path) -> None:
    try:
        relative = lexical_target.relative_to(root)
    except ValueError as exc:
        raise ExecutionTargetResolutionError("Target escapes the configured workspace boundary.") from exc
    current = root
    for component in relative.parts:
        current = current / component
        if not current.exists() and not current.is_symlink():
            break
        metadata = current.lstat()
        if current.is_symlink() or _is_reparse_point(metadata):
            raise ExecutionTargetResolutionError("Symlink, junction, or reparse-point targets are not permitted.")


class FilesystemExecutionTargetResolver:
    """Resolve file targets to digest-only identities inside one trusted root."""

    def __init__(
        self,
        workspace_root: str | pathlib.Path,
        *,
        path_argument_keys: set[str] | None = None,
        max_content_bytes: int = 64 * 1024 * 1024,
        resolver_id: str = "aana.filesystem-target-resolver.v1",
    ) -> None:
        root = pathlib.Path(workspace_root).resolve(strict=True)
        if not root.is_dir():
            raise ValueError("workspace_root must resolve to an existing directory.")
        self.workspace_root = root
        self.path_argument_keys = {str(item).lower() for item in (path_argument_keys or DEFAULT_PATH_ARGUMENT_KEYS)}
        self.max_content_bytes = int(max_content_bytes)
        self.resolver_id = str(resolver_id)

    def resolve(self, arguments: dict[str, Any]) -> dict[str, Any]:
        candidates = _collect_paths(arguments, self.path_argument_keys)
        if not candidates:
            raise ExecutionTargetResolutionError("No filesystem target argument was found.")
        targets = []
        root_text = os.path.normcase(str(self.workspace_root))
        for argument_path, raw_target in candidates:
            requested = pathlib.Path(raw_target)
            lexical = pathlib.Path(os.path.abspath(str(requested if requested.is_absolute() else self.workspace_root / requested)))
            try:
                lexical_common = os.path.commonpath([root_text, os.path.normcase(str(lexical))])
            except ValueError as exc:
                raise ExecutionTargetResolutionError("Target is on a different filesystem boundary.") from exc
            if lexical_common != root_text:
                raise ExecutionTargetResolutionError("Target escapes the configured workspace boundary.")
            _assert_no_alias_components(self.workspace_root, lexical)
            try:
                snapshot = snapshot_confined_file(
                    lexical,
                    roots=(self.workspace_root,),
                    max_bytes=self.max_content_bytes,
                )
            except FileNotFoundError as exc:
                raise ExecutionTargetResolutionError(
                    "Non-existing targets require a specialized atomic-create binder."
                ) from exc
            except (OSError, ValueError) as exc:
                raise ExecutionTargetResolutionError(str(exc)) from exc
            canonical = snapshot.canonical_path
            canonical_text = os.path.normcase(str(canonical))
            try:
                canonical_common = os.path.commonpath([root_text, canonical_text])
            except ValueError as exc:
                raise ExecutionTargetResolutionError("Resolved target is on a different filesystem boundary.") from exc
            if canonical_common != root_text:
                raise ExecutionTargetResolutionError("Resolved target escapes the configured workspace boundary.")

            metadata = snapshot.metadata
            identity: dict[str, Any] = {
                "device": int(metadata.st_dev),
                "inode": int(metadata.st_ino),
                "mode": int(metadata.st_mode),
                "size": int(metadata.st_size),
                "mtime_ns": int(metadata.st_mtime_ns),
                "link_count": int(metadata.st_nlink),
                "content_sha256": hashlib.sha256(snapshot.content).hexdigest(),
            }
            targets.append(
                {
                    "argument_path_digest": _sha256(argument_path),
                    "canonical_path_digest": _sha256(canonical_text),
                    "relative_path_digest": _sha256(canonical.relative_to(self.workspace_root).as_posix()),
                    "exists": True,
                    "target_kind": "file",
                    "identity": identity,
                }
            )
        return {
            "binding_version": EXECUTION_TARGET_BINDING_VERSION,
            "resolver_id": self.resolver_id,
            # A resolver only observes an object.  Only
            # ExecutorConsumedTargetBinder may promote this to
            # ``executor_consumed`` after pairing it with an invoker that
            # acquires and consumes that exact object/version.
            "binding_mode": "preinvoke_recheck",
            "workspace_root_digest": _sha256(root_text),
            "resolution_complete": True,
            "target_count": len(targets),
            "targets": sorted(targets, key=lambda item: (item["argument_path_digest"], item["canonical_path_digest"])),
            "raw_paths_logged": False,
            "raw_contents_logged": False,
        }

    def __call__(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return self.resolve(arguments)


class ExecutorConsumedTargetBinder:
    """Pair a deterministic resolver with a trusted capability-consuming invoker.

    The invoker is part of the trusted executor boundary. It must acquire and
    consume the same object or provider version represented by ``resolve``;
    calling the original path-based closure without such a capability does not
    satisfy this contract.
    """

    def __init__(
        self,
        resolver: Callable[[dict[str, Any]], dict[str, Any]] | Any,
        invoker: Callable[[dict[str, Any], dict[str, Any]], Any],
    ) -> None:
        if not callable(invoker):
            raise TypeError("invoker must be callable.")
        self.resolver = resolver
        self.invoker = invoker

    def resolve(self, arguments: dict[str, Any]) -> dict[str, Any]:
        resolve = getattr(self.resolver, "resolve", None)
        binding = resolve(arguments) if callable(resolve) else self.resolver(arguments)
        if not isinstance(binding, dict):
            raise ExecutionTargetResolutionError("Resolver must return a binding object.")
        return {**binding, "binding_mode": "executor_consumed"}

    def invoke(
        self,
        arguments: dict[str, Any],
        expected_binding: dict[str, Any],
    ) -> Any:
        return self.invoker(arguments, expected_binding)


__all__ = [
    "EXECUTION_TARGET_BINDING_VERSION",
    "ExecutionTargetResolutionError",
    "ExecutorConsumedTargetBinder",
    "FilesystemExecutionTargetResolver",
    "attest_execution_target_binding",
    "execution_target_binding_digest",
    "execution_target_path_digest",
    "verify_execution_target_binding",
]
