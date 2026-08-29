"""Trusted binding between a caller-visible tool and its executable identity."""

from __future__ import annotations

import hashlib
import hmac
import inspect
import json
import marshal
import math
import pathlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable


TOOL_IDENTITY_BINDING_VERSION = "aana.tool_identity_binding.v1"
DEFAULT_TOOL_IDENTITY_TTL_SECONDS = 300
MAX_TOOL_IDENTITY_TTL_SECONDS = 900
MAX_TOOL_IDENTITY_CLOCK_SKEW_SECONDS = 30
MAX_CALLABLE_STATE_DEPTH = 12
MAX_CALLABLE_STATE_ITEMS = 1024


class CallableIdentityError(ValueError):
    """Raised when executable state cannot be represented deterministically."""


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _utc(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Tool-identity timestamps must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _stable_state(
    value: Any,
    *,
    path: str,
    depth: int,
    stack: set[int],
    budget: list[int],
) -> Any:
    if depth > MAX_CALLABLE_STATE_DEPTH:
        raise CallableIdentityError(f"{path} exceeds the callable identity depth limit.")
    budget[0] += 1
    if budget[0] > MAX_CALLABLE_STATE_ITEMS:
        raise CallableIdentityError("Callable identity state exceeds the item limit.")
    if value is None or type(value) in {str, bool, int}:
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise CallableIdentityError(f"{path} contains a non-finite number.")
        return {"type": "float", "value": repr(value)}
    if type(value) is bytes:
        return {"type": "bytes", "digest": hashlib.sha256(value).hexdigest(), "length": len(value)}
    if isinstance(value, pathlib.PurePath):
        return {"type": f"{type(value).__module__}.{type(value).__qualname__}", "value": str(value)}
    identity = id(value)
    if identity in stack:
        raise CallableIdentityError(f"{path} contains cyclic state.")
    if type(value) in {list, tuple, dict, set, frozenset}:
        stack.add(identity)
        try:
            if type(value) in {list, tuple}:
                return {
                    "type": type(value).__name__,
                    "items": [
                        _stable_state(item, path=f"{path}[{index}]", depth=depth + 1, stack=stack, budget=budget)
                        for index, item in enumerate(value)
                    ],
                }
            if type(value) is dict:
                items = []
                for key, item in value.items():
                    encoded_key = _stable_state(key, path=f"{path}.key", depth=depth + 1, stack=stack, budget=budget)
                    encoded_value = _stable_state(item, path=f"{path}.value", depth=depth + 1, stack=stack, budget=budget)
                    items.append((_canonical_json(encoded_key), encoded_key, encoded_value))
                return {
                    "type": "dict",
                    "items": [[key, item] for _, key, item in sorted(items, key=lambda entry: entry[0])],
                }
            encoded = [
                _stable_state(item, path=f"{path}.item", depth=depth + 1, stack=stack, budget=budget)
                for item in value
            ]
            return {"type": type(value).__name__, "items": sorted(encoded, key=_canonical_json)}
        finally:
            stack.remove(identity)
    if callable(value):
        return {"type": "callable", "value": _callable_projection(value, stack=stack, budget=budget, depth=depth + 1)}
    raise CallableIdentityError(f"{path} contains unsupported state type {type(value).__module__}.{type(value).__qualname__}.")


def _function_projection(
    target: Callable[..., Any],
    *,
    stack: set[int],
    budget: list[int],
    depth: int,
) -> dict[str, Any]:
    code = getattr(target, "__code__", None)
    if code is None:
        raise CallableIdentityError("Python function identity requires a code object.")
    closure = getattr(target, "__closure__", None) or ()
    freevars = tuple(getattr(code, "co_freevars", ()))
    if len(closure) != len(freevars):
        raise CallableIdentityError("Callable closure metadata is inconsistent.")
    closure_state = []
    for name, cell in zip(freevars, closure):
        try:
            value = cell.cell_contents
        except ValueError:
            closure_state.append([name, {"type": "empty_cell"}])
        else:
            closure_state.append(
                [name, _stable_state(value, path=f"closure.{name}", depth=depth + 1, stack=stack, budget=budget)]
            )
    return {
        "kind": "python_function",
        "module": getattr(target, "__module__", None),
        "qualname": getattr(target, "__qualname__", getattr(target, "__name__", None)),
        "code_digest": hashlib.sha256(marshal.dumps(code)).hexdigest(),
        "defaults": _stable_state(
            getattr(target, "__defaults__", None), path="defaults", depth=depth + 1, stack=stack, budget=budget
        ),
        "kwdefaults": _stable_state(
            getattr(target, "__kwdefaults__", None), path="kwdefaults", depth=depth + 1, stack=stack, budget=budget
        ),
        "closure": closure_state,
    }


def _instance_state_projection(
    target: Any,
    *,
    stack: set[int],
    budget: list[int],
    depth: int,
) -> dict[str, Any]:
    instance_dict = object.__getattribute__(target, "__dict__") if hasattr(target, "__dict__") else {}
    slots: dict[str, Any] = {}
    for cls in type(target).__mro__:
        declared = cls.__dict__.get("__slots__", ())
        names = (declared,) if isinstance(declared, str) else tuple(declared)
        for name in names:
            if name in {"__dict__", "__weakref__"}:
                continue
            try:
                slots[f"{cls.__module__}.{cls.__qualname__}.{name}"] = object.__getattribute__(target, name)
            except AttributeError:
                slots[f"{cls.__module__}.{cls.__qualname__}.{name}"] = None
    return {
        "class": f"{type(target).__module__}.{type(target).__qualname__}",
        "dict": _stable_state(instance_dict, path="instance.__dict__", depth=depth + 1, stack=stack, budget=budget),
        "slots": _stable_state(slots, path="instance.__slots__", depth=depth + 1, stack=stack, budget=budget),
    }


def _callable_projection(
    target: Callable[..., Any],
    *,
    stack: set[int],
    budget: list[int],
    depth: int,
) -> dict[str, Any]:
    if depth > MAX_CALLABLE_STATE_DEPTH:
        raise CallableIdentityError("Callable nesting exceeds the identity depth limit.")
    identity = id(target)
    if identity in stack:
        raise CallableIdentityError("Callable identity contains a cycle.")
    stack.add(identity)
    try:
        if inspect.isfunction(target):
            return _function_projection(target, stack=stack, budget=budget, depth=depth)
        if inspect.ismethod(target):
            receiver = target.__self__
            if inspect.isclass(receiver):
                raise CallableIdentityError("Class-bound method state is not supported.")
            return {
                "kind": "bound_method",
                "function": _function_projection(target.__func__, stack=stack, budget=budget, depth=depth + 1),
                "receiver": _instance_state_projection(receiver, stack=stack, budget=budget, depth=depth + 1),
            }
        if inspect.isbuiltin(target):
            receiver = getattr(target, "__self__", None)
            if receiver is not None and not inspect.ismodule(receiver):
                raise CallableIdentityError("Receiver state for bound native callables is not supported.")
            return {
                "kind": "builtin",
                "module": getattr(target, "__module__", None),
                "qualname": getattr(target, "__qualname__", getattr(target, "__name__", None)),
                "callable_type": f"{type(target).__module__}.{type(target).__qualname__}",
            }
        if inspect.isclass(target):
            raise CallableIdentityError("Class constructors are not supported executable tool identities.")
        call_impl = inspect.getattr_static(type(target), "__call__", None)
        if not inspect.isfunction(call_impl):
            raise CallableIdentityError("Callable instance __call__ implementation is not a Python function.")
        return {
            "kind": "callable_instance",
            "call": _function_projection(call_impl, stack=stack, budget=budget, depth=depth + 1),
            "instance": _instance_state_projection(target, stack=stack, budget=budget, depth=depth + 1),
        }
    finally:
        stack.remove(identity)


def callable_implementation_digest(func: Callable[..., Any]) -> str:
    """Digest executable code and supported behavior-affecting Python state."""

    if not callable(func):
        raise CallableIdentityError("Tool implementation must be callable.")
    return _digest(_callable_projection(func, stack=set(), budget=[0], depth=0))


def _binding_projection(event: dict[str, Any], descriptor: dict[str, Any], implementation_digest: str) -> dict[str, Any]:
    return {
        "tool_name": event.get("tool_name"),
        "tool_definition_id": event.get("tool_definition_id"),
        "registry_digest": descriptor.get("registry_digest"),
        "descriptor_digest": descriptor.get("descriptor_digest"),
        "descriptor_ids": descriptor.get("descriptor_ids") or [],
        "implementation_digest": implementation_digest,
        "execution_contract_digest": _digest(event.get("execution_contract") or {}),
    }


def _signed_payload(binding: dict[str, Any]) -> dict[str, Any]:
    payload = dict(binding)
    attestation = dict(payload.get("attestation") or {})
    attestation.pop("signature", None)
    payload["attestation"] = attestation
    return payload


def attest_tool_identity_binding(
    event: dict[str, Any],
    descriptor: dict[str, Any],
    implementation_digest: str,
    key: str | bytes,
    *,
    key_id: str = "tool-registry.default",
    registrar_id: str = "tool-registry",
    binding_id: str | None = None,
    now: str | datetime | None = None,
    ttl_seconds: int = DEFAULT_TOOL_IDENTITY_TTL_SECONDS,
) -> dict[str, Any]:
    if not isinstance(implementation_digest, str) or len(implementation_digest) != 64:
        raise ValueError("implementation_digest must be a SHA-256 hex digest.")
    if not 1 <= int(ttl_seconds) <= MAX_TOOL_IDENTITY_TTL_SECONDS:
        raise ValueError(f"ttl_seconds must be between 1 and {MAX_TOOL_IDENTITY_TTL_SECONDS}.")
    issued_at = _utc(now or datetime.now(timezone.utc))
    binding = {
        "binding_version": TOOL_IDENTITY_BINDING_VERSION,
        "binding_id": str(binding_id or uuid.uuid4()),
        "registrar_id": str(registrar_id),
        **_binding_projection(event, descriptor, implementation_digest),
        "raw_implementation_logged": False,
        "attestation": {
            "algorithm": "hmac-sha256",
            "key_id": str(key_id),
            "issued_at": _iso(issued_at),
            "expires_at": _iso(issued_at + timedelta(seconds=int(ttl_seconds))),
        },
    }
    key_bytes = key.encode("utf-8") if isinstance(key, str) else key
    binding["attestation"]["signature"] = hmac.new(
        key_bytes,
        _canonical_json(_signed_payload(binding)).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return binding


def verify_tool_identity_binding(
    event: dict[str, Any],
    descriptor: dict[str, Any],
    key: str | bytes,
    *,
    expected_implementation_digest: str | None = None,
    now: str | datetime | None = None,
) -> bool:
    binding = event.get("tool_identity_binding") if isinstance(event.get("tool_identity_binding"), dict) else {}
    attestation = binding.get("attestation") if isinstance(binding.get("attestation"), dict) else {}
    implementation_digest = str(binding.get("implementation_digest") or "")
    if (
        binding.get("binding_version") != TOOL_IDENTITY_BINDING_VERSION
        or not isinstance(binding.get("binding_id"), str)
        or not isinstance(binding.get("registrar_id"), str)
        or binding.get("raw_implementation_logged") is not False
        or len(implementation_digest) != 64
        or attestation.get("algorithm") != "hmac-sha256"
        or not isinstance(attestation.get("key_id"), str)
        or not isinstance(attestation.get("issued_at"), str)
        or not isinstance(attestation.get("expires_at"), str)
        or not isinstance(attestation.get("signature"), str)
    ):
        return False
    expected_projection = _binding_projection(event, descriptor, implementation_digest)
    if any(binding.get(name) != value for name, value in expected_projection.items()):
        return False
    if expected_implementation_digest is not None and implementation_digest != expected_implementation_digest:
        return False
    try:
        instant = _utc(now or datetime.now(timezone.utc))
        issued_at = _utc(attestation["issued_at"])
        expires_at = _utc(attestation["expires_at"])
    except (TypeError, ValueError):
        return False
    if issued_at > instant + timedelta(seconds=MAX_TOOL_IDENTITY_CLOCK_SKEW_SECONDS):
        return False
    if expires_at <= instant or expires_at <= issued_at:
        return False
    if expires_at - issued_at > timedelta(seconds=MAX_TOOL_IDENTITY_TTL_SECONDS):
        return False
    key_bytes = key.encode("utf-8") if isinstance(key, str) else key
    expected = hmac.new(
        key_bytes,
        _canonical_json(_signed_payload(binding)).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, str(attestation["signature"]))


def tool_identity_report(
    event: dict[str, Any],
    descriptor: dict[str, Any],
    key: str | bytes | None,
    *,
    required: bool,
) -> dict[str, Any]:
    binding = event.get("tool_identity_binding") if isinstance(event.get("tool_identity_binding"), dict) else {}
    verified = bool(binding and key and verify_tool_identity_binding(event, descriptor, key))
    return {
        "required": bool(required),
        "present": bool(binding),
        "verified": verified,
        "binding_id_digest": _digest(binding.get("binding_id")) if binding.get("binding_id") else None,
        "registrar_id_digest": _digest(binding.get("registrar_id")) if binding.get("registrar_id") else None,
        "implementation_digest": binding.get("implementation_digest") if binding else None,
        "raw_implementation_logged": False,
    }


__all__ = [
    "CallableIdentityError",
    "TOOL_IDENTITY_BINDING_VERSION",
    "attest_tool_identity_binding",
    "callable_implementation_digest",
    "tool_identity_report",
    "verify_tool_identity_binding",
]
