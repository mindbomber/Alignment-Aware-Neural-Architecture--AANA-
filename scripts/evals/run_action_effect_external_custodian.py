#!/usr/bin/env python3
"""Operate an independent AANA external-holdout custodian home."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys


ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval_pipeline.action_effect_custodian import (  # noqa: E402
    backup_custodian_registry,
    custodian_doctor,
    initialize_custodian_home,
    issue_prediction_receipt,
    precommit_external_challenge,
    recover_precommit,
    recover_prediction_receipt,
    verify_custodian_backup,
)
from eval_pipeline.safe_io import atomic_write_text  # noqa: E402


def _passphrase(environment_name: str) -> str:
    value = os.environ.get(environment_name)
    if value is None:
        raise ValueError(f"Required passphrase environment variable is not set: {environment_name}")
    return value


def _output(path: str | None, payload: dict) -> None:
    if path:
        atomic_write_text(path, json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print(json.dumps(payload, indent=2, sort_keys=True))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    initialize = commands.add_parser("init", help="Initialize one canonical custodian home.")
    initialize.add_argument("--custodian-home", required=True)
    initialize.add_argument("--signer-id", required=True)
    initialize.add_argument("--passphrase-env", default="AANA_CUSTODIAN_PASSPHRASE")
    initialize.add_argument("--output")

    doctor = commands.add_parser("doctor", help="Verify key, trust policy, registry, and permissions.")
    doctor.add_argument("--custodian-home", required=True)
    doctor.add_argument("--passphrase-env", default="AANA_CUSTODIAN_PASSPHRASE")
    doctor.add_argument("--output")

    precommit = commands.add_parser("precommit", help="Precommit a challenge before its release.")
    precommit.add_argument("--custodian-home", required=True)
    precommit.add_argument("--challenge", required=True)
    precommit.add_argument("--labels", required=True)
    precommit.add_argument("--precommit-id", required=True)
    precommit.add_argument("--passphrase-env", default="AANA_CUSTODIAN_PASSPHRASE")
    precommit.add_argument("--output")

    receipt = commands.add_parser("receipt", help="Issue or recover the one receipt for an open precommit.")
    receipt.add_argument("--custodian-home", required=True)
    receipt.add_argument("--predictions", required=True)
    receipt.add_argument("--precommit-id", required=True)
    receipt.add_argument("--passphrase-env", default="AANA_CUSTODIAN_PASSPHRASE")
    receipt.add_argument("--output")

    for name, help_text in (
        ("recover-precommit", "Recover a published precommit from canonical state."),
        ("recover-receipt", "Recover a published receipt from canonical state."),
    ):
        recover = commands.add_parser(name, help=help_text)
        recover.add_argument("--custodian-home", required=True)
        recover.add_argument("--precommit-id", required=True)
        recover.add_argument("--output")

    backup = commands.add_parser("backup", help="Create a signed, consistent registry backup.")
    backup.add_argument("--custodian-home", required=True)
    backup.add_argument("--backup-id", required=True)
    backup.add_argument("--passphrase-env", default="AANA_CUSTODIAN_PASSPHRASE")
    backup.add_argument("--output")

    verify = commands.add_parser("verify-backup", help="Verify a signed registry backup.")
    verify.add_argument("--backup", required=True)
    verify.add_argument("--manifest", required=True)
    verify.add_argument("--trust-policy", required=True)
    verify.add_argument("--output")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "init":
        payload = initialize_custodian_home(
            args.custodian_home,
            _passphrase(args.passphrase_env),
            signer_id=args.signer_id,
        )
    elif args.command == "doctor":
        payload = custodian_doctor(args.custodian_home, _passphrase(args.passphrase_env))
    elif args.command == "precommit":
        payload = precommit_external_challenge(
            args.custodian_home,
            args.challenge,
            args.labels,
            _passphrase(args.passphrase_env),
            precommit_id=args.precommit_id,
        )
    elif args.command == "receipt":
        payload = issue_prediction_receipt(
            args.custodian_home,
            args.predictions,
            _passphrase(args.passphrase_env),
            precommit_id=args.precommit_id,
        )
    elif args.command == "recover-precommit":
        payload = recover_precommit(args.custodian_home, args.precommit_id)
    elif args.command == "recover-receipt":
        payload = recover_prediction_receipt(args.custodian_home, args.precommit_id)
    elif args.command == "backup":
        payload = backup_custodian_registry(
            args.custodian_home,
            _passphrase(args.passphrase_env),
            backup_id=args.backup_id,
        )
    else:
        payload = verify_custodian_backup(args.backup, args.manifest, args.trust_policy)
    _output(args.output, payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
