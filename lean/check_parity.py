"""From the repository root, run `python -m lean.check_parity` with Lean 4 on PATH."""

import json
import math
import os
import struct
import subprocess
import tempfile
from pathlib import Path

from eval_pipeline.aix import DEFAULT_THRESHOLDS, decision_from_score


LEAN_DIR = Path(__file__).resolve().parent


def lean_float(value):
    # Preserve binary64 exactly, even one ULP from a threshold or for NaN.
    bits = struct.unpack(">Q", struct.pack(">d", value))[0]
    return f"(Float.ofBits 0x{bits:016x})"


def parity_cases():
    for thresholds in (
        None,
        {"accept": 0.9, "revise": 0.7, "defer": 0.4},
        {"accept": 0.5, "revise": 0.5, "defer": 0.5},
        {"accept": 0.2, "revise": 0.8, "defer": 0.6},
    ):
        scores = {-math.inf, -1.0, 0.0, 1.0, 2.0, math.inf}
        for cutoff in (thresholds or DEFAULT_THRESHOLDS).values():
            scores.update((math.nextafter(cutoff, -math.inf), cutoff, math.nextafter(cutoff, math.inf)))
        for score in [*sorted(scores), -0.0, math.nan]:
            for blockers in (None, [], [""], ["privacy", "policy"]):
                yield score, blockers, thresholds


def main():
    checks = []
    for score, blockers, thresholds in parity_cases():
        call = f"decisionFromScore {lean_float(score)}"
        if blockers is not None:
            call += f" {json.dumps(blockers)}"
        if thresholds is not None:
            fields = ", ".join(f"{key} := {lean_float(value)}" for key, value in thresholds.items())
            call += f" (thresholds := {{ {fields} }})"
        expected = decision_from_score(score, blockers, thresholds)
        checks.append(f"#guard {call} == .{expected}")

    with tempfile.TemporaryDirectory() as build_dir:
        module = Path(build_dir) / "AanaDecision.olean"
        subprocess.run(
            ["lean", "-DwarningAsError=true", "-o", str(module), "AanaDecision.lean"],
            cwd=LEAN_DIR,
            check=True,
        )
        subprocess.run(
            ["lean", "-DwarningAsError=true", "--stdin"],
            cwd=LEAN_DIR,
            env={**os.environ, "LEAN_PATH": build_dir},
            input="import AanaDecision\nopen AANA\n" + "\n".join(checks) + "\n",
            text=True,
            check=True,
        )
    print(f"Lean checked the proof and matched Python on {len(checks)} decisions.")


if __name__ == "__main__":
    main()
