"""Run the published synthetic demo and validate its exact contract."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

BASE = Path(__file__).resolve().parents[1]
DEMO = BASE / "examples" / "demo.sh"
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


class DemoContract(unittest.TestCase):
    def test_demo_pins_head_and_shows_each_expected_result(self):
        with tempfile.TemporaryDirectory(prefix="treecustody demo ") as tmp:
            root = Path(tmp).resolve()
            receipts = root / "fixture directory"
            receipts.mkdir()
            result = subprocess.run(["sh", str(DEMO)], cwd=root,
                                    env=dict(CLEAN_ENV, TMPDIR=str(receipts), GIT_PAGER='false'),
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            *records, summary = result.stdout.splitlines()
            self.assertEqual(len(records), 4)
            unchanged, changed, checkout, head = map(json.loads, records)
            self.assertEqual(unchanged["status"], "unchanged")
            self.assertEqual(unchanged["path_changes"], [])
            self.assertEqual(changed["status"], "changed")
            self.assertEqual(changed["path_changes"][0]["changes"], ["content"])
            self.assertEqual(checkout["status"], "mismatch")
            self.assertEqual(checkout["mismatch"], ["root", "branch"])
            self.assertEqual(head["status"], "mismatch")
            self.assertEqual(head["mismatch"], ["head"])
            self.assertIn("wrong-head=1", summary)
            self.assertEqual(list(receipts.iterdir()), [], "synthetic checkouts remained")

    def test_inherited_git_variables_block_before_invoking_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            marker = root / "git-called"
            bin_dir = root / "bin"
            bin_dir.mkdir()
            fake_git = bin_dir / "git"
            # This fixture never runs a real Git command if the guard fails.
            fake_git.write_text('#!/bin/sh\nprintf called > "$DEMO_GIT_MARKER"\nexit 99\n')
            fake_git.chmod(0o755)
            receipts = root / "fixture"
            receipts.mkdir()
            secret = "synthetic-secret-marker"
            env = dict(CLEAN_ENV, PATH=str(bin_dir) + os.pathsep + CLEAN_ENV["PATH"],
                       TMPDIR=str(receipts), GIT_INDEX_FILE=secret,
                       DEMO_GIT_MARKER=str(marker))
            result = subprocess.run(["sh", str(DEMO)], cwd=root, env=env,
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertFalse(marker.exists(), "Git ran before checking its environment")
            self.assertNotIn(secret, result.stdout + result.stderr)
            self.assertIn("inherited Git environment", result.stderr)
            self.assertEqual(list(receipts.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
