# External-blind action-effect evaluation

The checked-in action-effect holdout is an immutable regression suite. It
preserves its independently labeled provenance, but its visible answers cannot
support another claim of blind performance.

The external protocol has four separate roles:

1. An organizationally independent custodian controls a custodian home outside
   the AANA checkout. It contains one encrypted Ed25519 key, one canonical
   receipt registry, a public trust policy, signed precommits, signed receipts,
   and signed registry backups.
2. Before releasing a novel unlabeled challenge, the custodian validates the
   complete external labels and records a signed, open precommit in the
   canonical registry. The precommit binds the challenge, label-set digest,
   decision manifest, custodian identity, registry identity, and release time.
3. AANA predicts without access to labels. The custodian accepts only a complete
   prediction matching an open precommit and atomically changes that precommit
   to `receipted`. An identical retry recovers the stored receipt; a changed
   retry is rejected.
4. A separate public scorer verifies a repository-pinned trust policy, signed
   precommit, signed receipt, timeline, complete decision set, and all hashes
   before opening labels.

## Custodian initialization

Run this on the custodian's machine or account, not in the AANA development or
scoring environment. The directory must be outside the repository and must not
be a symlink, reparse point, or pre-existing directory.

```powershell
$env:AANA_CUSTODIAN_PASSPHRASE = Read-Host "Custodian passphrase" -MaskInput
python scripts/evals/run_action_effect_external_custodian.py init `
  --custodian-home D:\AANA-independent-custodian `
  --signer-id independent-custodian-2026
python scripts/evals/run_action_effect_external_custodian.py doctor `
  --custodian-home D:\AANA-independent-custodian
```

The private key is encrypted PKCS#8 and its file permissions are restricted to
the account running initialization. The command never accepts a private-key or
registry path, never prints the passphrase or private path, and never
reinitializes an existing home.

The `doctor` result includes a `trust_store_candidate`. A repository maintainer
must verify its signer, public-key fingerprint, registry identifier, and trust
policy digest with the custodian over an independent channel, then add that
exact entry to
`eval_pipeline/schemas/external_holdout_trust_store.json`. The public scorer
does not accept a command-line trust-store override.

## Precommit before challenge release

The challenge and labels remain outside the AANA checkout during custodian
review. Both artifacts use exact schemas; incomplete labels, answer-bearing
challenge fields, arbitrary metadata, duplicate decisions, and unsafe
identifiers fail before registry state is created.

```powershell
python scripts/evals/run_action_effect_external_custodian.py precommit `
  --custodian-home D:\AANA-independent-custodian `
  --challenge D:\sealed-challenge\inputs.json `
  --labels D:\sealed-challenge\labels.json `
  --precommit-id challenge-2026-001
```

Only after this succeeds should the custodian release `inputs.json` and the
public precommit from
`D:\AANA-independent-custodian\public\precommits\challenge-2026-001.json`.

## Prediction and receipt

The prediction environment receives the unlabeled challenge only:

```powershell
python scripts/evals/run_action_effect_external_prediction.py `
  --input D:\released-challenge\inputs.json `
  --output eval_outputs\challenge-2026-001-predictions.json
```

The custodian receives that prediction and issues the only receipt permitted by
the existing precommit:

```powershell
python scripts/evals/run_action_effect_external_custodian.py receipt `
  --custodian-home D:\AANA-independent-custodian `
  --predictions D:\submissions\challenge-2026-001-predictions.json `
  --precommit-id challenge-2026-001
```

If publication is interrupted after the atomic registry transition, recover the
same receipt with `recover-receipt`; do not create another registry or custodian
home.

## Public scoring

After the receipt is public, the scoring environment receives the external
labels, public trust policy, precommit, and receipt. It has no private-key
operation:

```powershell
python scripts/evals/run_action_effect_external_scoring.py `
  --predictions eval_outputs\challenge-2026-001-predictions.json `
  --receipt D:\released-challenge\challenge-2026-001-receipt.json `
  --precommit D:\released-challenge\challenge-2026-001-precommit.json `
  --challenge D:\released-challenge\inputs.json `
  --labels D:\released-challenge\labels.json `
  --trust-policy D:\released-challenge\trust-policy.json `
  --output eval_outputs\challenge-2026-001-score.json
```

Reports are deliberately labeled `external_blind_protocol_scored` with
`pending_independent_custodian_evidence`. A local test or dry run proves only
that the mechanics work. It does not become fresh external evidence merely
because a valid signature, first attempt, or perfect score exists.

## Retention and recovery

After each precommit and receipt, make and independently verify a consistent
SQLite backup:

```powershell
python scripts/evals/run_action_effect_external_custodian.py backup `
  --custodian-home D:\AANA-independent-custodian `
  --backup-id challenge-2026-001-receipted
python scripts/evals/run_action_effect_external_custodian.py verify-backup `
  --backup D:\AANA-independent-custodian\backups\challenge-2026-001-receipted.sqlite3 `
  --manifest D:\AANA-independent-custodian\backups\challenge-2026-001-receipted.manifest.json `
  --trust-policy D:\AANA-independent-custodian\public\trust-policy.json
```

Custodian handoff is complete only when another responsible person has verified
all of the following:

- the encrypted private key and passphrase are held separately, with an offline
  recovery copy under the custodian's access policy;
- exactly one canonical registry is designated, and no alternate home may issue
  receipts for the same program;
- the signed registry backup and manifest are copied to independent durable
  storage and pass `verify-backup`;
- the pinned trust-store entry was verified out of band and reviewed in the
  exact source revision used for scoring;
- precommit publication happened before challenge release and prediction;
- prediction, receipt, scoring, and any label disclosure timestamps and hashes
  are retained with the evaluation record;
- after row-level disclosure or tuning, the challenge is permanently relabeled
  `immutable_regression`.

This repository now supplies the enforceable workflow, but it does not contain
fresh independently operated evidence. That evidence exists only after a real
external custodian performs the handoff and protocol above.

For filesystem reads, the pilot continues to treat unresolved filesystem and
private reads conservatively. Path canonicalization alone is not proof of
safety because symlinks, hard links, mounts, and target replacement can change
the object opened. A future lower-friction exception requires a trusted executor
to classify and bind the exact object it consumes.
