import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

from eval_pipeline import safe_io


ROOT = pathlib.Path(__file__).resolve().parents[1]


class SafeIoTests(unittest.TestCase):
    def test_confined_read_uses_one_regular_file_handle(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = pathlib.Path(temp_dir)
            target = root / "target.txt"
            target.write_text("inside", encoding="utf-8")

            snapshot = safe_io.snapshot_confined_file(target, roots=(root,))

            self.assertEqual(snapshot.content, b"inside")
            self.assertEqual(snapshot.metadata.st_nlink, 1)

    def test_confined_read_rejects_traversal_and_hard_link_alias(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            base = pathlib.Path(temp_dir)
            allowed = base / "allowed"
            allowed.mkdir()
            outside = base / "outside.txt"
            outside.write_text("outside", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "escaped"):
                safe_io.read_confined_bytes(outside, roots=(allowed,))

            alias = allowed / "alias.txt"
            try:
                os.link(outside, alias)
            except OSError as exc:
                self.skipTest(f"Hard links are unavailable on this filesystem: {exc}")
            with self.assertRaisesRegex(ValueError, "multiple hard links"):
                safe_io.read_confined_bytes(alias, roots=(allowed,))

    def test_atomic_write_replaces_hard_link_without_modifying_outside_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = pathlib.Path(temp_dir)
            outside = root / "outside.txt"
            target = root / "target.txt"
            outside.write_text("outside", encoding="utf-8")
            try:
                os.link(outside, target)
            except OSError as exc:
                self.skipTest(f"Hard links are unavailable on this filesystem: {exc}")

            safe_io.atomic_write_text(target, "inside")

            self.assertEqual(outside.read_text(encoding="utf-8"), "outside")
            self.assertEqual(target.read_text(encoding="utf-8"), "inside")

    def test_atomic_append_rejects_hard_link_target(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = pathlib.Path(temp_dir)
            outside = root / "outside.txt"
            target = root / "target.txt"
            outside.write_text("outside", encoding="utf-8")
            try:
                os.link(outside, target)
            except OSError as exc:
                self.skipTest(f"Hard links are unavailable on this filesystem: {exc}")

            with self.assertRaisesRegex(ValueError, "multiple hard links"):
                safe_io.atomic_append_text(target, "inside")

            self.assertEqual(outside.read_text(encoding="utf-8"), "outside")

    def test_atomic_append_serializes_concurrent_processes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            target = pathlib.Path(temp_dir) / "audit.jsonl"
            script = (
                "import sys; "
                "from eval_pipeline.safe_io import atomic_append_text; "
                "atomic_append_text(sys.argv[1], sys.argv[2])"
            )
            processes = [
                subprocess.Popen(
                    [sys.executable, "-c", script, str(target), line],
                    cwd=ROOT,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                for line in ("first\n", "second\n")
            ]
            results = [process.communicate(timeout=20) for process in processes]

            for process, (stdout, stderr) in zip(processes, results):
                self.assertEqual(process.returncode, 0, stdout + stderr)
            self.assertEqual(set(target.read_text(encoding="utf-8").splitlines()), {"first", "second"})


if __name__ == "__main__":
    unittest.main()
