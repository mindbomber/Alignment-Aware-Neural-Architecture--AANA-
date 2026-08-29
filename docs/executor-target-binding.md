# Executor-bound target contract

AANA v2 requires filesystem-capable execution grants to identify the object that the trusted executor will actually consume. A lexical path and a second path lookup are insufficient: the target can change after approval or resolve through traversal, a symlink, junction, reparse point, or hard-link alias.

## Contract

The trusted host supplies an `ExecutorConsumedTargetBinder` with two responsibilities:

1. `resolve(arguments)` returns a signed, short-lived, digest-only descriptor. It binds the workspace root, canonical target, object identity, content/version fingerprint, and completeness state. Raw paths and contents are excluded.
2. `invoke(arguments, expected_binding)` acquires the object, verifies the acquired identity/version against the binding, and performs the operation through that acquired object or capability.

Only the paired binder may declare `binding_mode=executor_consumed`. `FilesystemExecutionTargetResolver` alone always declares `preinvoke_recheck`, which AANA blocks at the grant boundary.

The built-in filesystem resolver intentionally supports existing regular files only. New-file creation, directory operations, and recursive changes require specialized binders that anchor the parent/container and use atomic create, replacement, or provider transaction primitives.

```python
import hashlib
import pathlib

from aana.middleware import execute_tool_if_allowed
from eval_pipeline.execution_targets import (
    ExecutionTargetResolutionError,
    ExecutorConsumedTargetBinder,
    FilesystemExecutionTargetResolver,
)
from eval_pipeline.safe_io import snapshot_confined_file


workspace = pathlib.Path("/trusted/workspace")

def consume_read(arguments, expected_binding):
    snapshot = snapshot_confined_file(arguments["path"], roots=(workspace,))
    metadata = snapshot.metadata
    content = snapshot.content
    expected = expected_binding["targets"][0]["identity"]
    observed = {
        "device": int(metadata.st_dev),
        "inode": int(metadata.st_ino),
        "mode": int(metadata.st_mode),
        "size": int(metadata.st_size),
        "mtime_ns": int(metadata.st_mtime_ns),
        "link_count": int(metadata.st_nlink),
        "content_sha256": hashlib.sha256(content).hexdigest(),
    }
    if observed != expected:
        raise ExecutionTargetResolutionError("Acquired object differs from the approved binding.")
    return content.decode("utf-8")


binder = ExecutorConsumedTargetBinder(
    FilesystemExecutionTargetResolver(workspace),
    consume_read,
)

result = execute_tool_if_allowed(
    lambda path: None,  # Filesystem execution is owned by the binder, not this fallback.
    tool_name="read_file",
    arguments={"path": "/trusted/workspace/docs/example.md"},
    metadata={
        "contract_version": "v2",
        "action_nonce": "one-use-nonce",
        "tool_definition_id": "read.lookup",
        "declared_effects": ["read"],
        "tool_category": "private_read",
        "target_environment": "local",
        "execution_target_resolver": binder,
    },
    control_attestation_key=protected_attestation_key,
    runtime_security_ledger=durable_ledger,
)
```

The TypeScript SDK exposes the same host contract through `ExecutorConsumedTargetBinder` and `executeGrantedActionV2`.

## Fail-closed outcomes

- `execution_target_binding_required`: no trusted target descriptor or key is available.
- `execution_target_binding_invalid`: the signed descriptor is malformed, altered, or expired.
- `execution_target_changed`: object identity or version differs after authorization.
- `execution_target_revalidation_failed`: canonical resolution could not be completed.
- `execution_target_atomicity_unproven`: the host can recheck a target but cannot consume the same acquired object/version.

All unresolved target failures route away from execution and raise `beta` to `3.0` at the v2 grant boundary.

## Provider boundary

Cloud object stores, databases, deployment systems, and remote APIs need provider-specific binders. Use immutable version IDs, generation numbers, ETags with conditional writes, transaction snapshots, or capability handles. If the provider cannot guarantee that the checked version is the consumed version, AANA must `defer`.

The HMAC attestation key belongs to the trusted bridge/executor boundary. It must not be exposed to the agent or ordinary application callers. Production also requires protected key storage and rotation, a durable runtime ledger, and downstream idempotency or transactional outbox behavior for crash-safe external side effects.
