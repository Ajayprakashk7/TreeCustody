"""End-to-end pre/post custody recipe with synthetic Git worktrees."""
import json
import os
import shlex
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

from treecustody import __version__

BASE = Path(__file__).resolve().parents[1]
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
CLEAN_ENV["PYTHONDONTWRITEBYTECODE"] = "1"


class AgentSession(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.repo = self.base / "repo"
        self.repo.mkdir()
        self.git("init", "-qb", "main")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "user.name", "Example fixture")
        (self.repo / "source.txt").write_text("baseline\n")
        self.git("add", "source.txt")
        self.git("commit", "-qm", "fixture")
        self.head = self.git("rev-parse", "HEAD").decode()
        self.tempbase = self.base / "receipts"
        self.tempbase.mkdir()
        # Tests exercise the actual CLI from source without installing a
        # package in the source checkout. The release smoke uses the wheel.
        self.cli = self.base / "treecustody"
        self.cli.write_text(
            "#!/bin/sh\nexec " + shlex.quote(sys.executable) + ' -B -m treecustody "$@"\n')
        self.cli.chmod(0o755)
        self.env = dict(CLEAN_ENV, PYTHONPATH=str(BASE), TREECUSTODY=str(self.cli),
                        TMPDIR=str(self.tempbase))
        self.recipe = BASE / "examples" / "agent-session.sh"

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args],
                                       env=CLEAN_ENV).strip()

    def run_recipe(self, *work, cwd=None, env=None, head=None, branch="refs/heads/main"):
        return subprocess.run(["sh", str(self.recipe), str(self.repo), branch,
                               head or self.head, "--", *map(str, work)],
                              cwd=cwd or self.repo, env=env or self.env,
                              capture_output=True, text=True, timeout=25)

    def assert_private_receipts_cleaned(self):
        self.assertEqual(list(self.tempbase.iterdir()), [])

    def test_unchanged_does_not_modify_checkout(self):
        p = self.run_recipe("sh", "-c", "printf 'work log\\n'")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["status"], "unchanged")
        self.assertIn("work log", p.stderr)
        self.assertEqual(self.git("status", "--porcelain"), b"")
        self.assert_private_receipts_cleaned()

    def test_same_head_working_change_requires_review(self):
        p = self.run_recipe("sh", "-c", "printf 'new content\\n' > source.txt")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(json.loads(p.stdout)["path_changes"][0]["changes"], ["content"])
        self.assertEqual(self.git("rev-parse", "HEAD").decode(), self.head)
        self.assert_private_receipts_cleaned()

    def test_file_directory_transition_is_reviewable_not_incomplete(self):
        p = self.run_recipe("sh", "-c", "rm source.txt && mkdir source.txt && printf 'child' > source.txt/part")
        self.assertEqual(p.returncode, 1, p.stderr)
        result = json.loads(p.stdout)
        self.assertEqual(result["status"], "changed")
        self.assertCountEqual([row["changes"] for row in result["path_changes"]], [["presence"], ["added"]])
        self.assertEqual(self.git("rev-parse", "HEAD").decode(), self.head)
        self.assert_private_receipts_cleaned()

    def test_wrong_worktree_blocks_before_work_command(self):
        other = self.base / "other"
        marker = self.base / "would-have-run"
        self.git("worktree", "add", "-qb", "alternate", str(other))
        p = self.run_recipe("touch", marker, cwd=other)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("preflight failed", p.stderr)
        self.assertFalse(marker.exists())
        self.assertEqual(p.stdout, "")
        self.assert_private_receipts_cleaned()

    def test_worktree_name_ending_newline_cannot_alias_expected_root(self):
        other = self.base / "repo\n"
        marker = self.base / "would-have-run"
        self.git("worktree", "add", "-qb", "alternate-newline", str(other))
        p = self.run_recipe("touch", marker, cwd=other)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertFalse(marker.exists())
        self.assert_private_receipts_cleaned()

    def test_expected_checkout_name_ending_newline_is_preserved(self):
        renamed = self.base / "repo\n"
        self.repo.rename(renamed)
        self.repo = renamed
        p = self.run_recipe("true")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["status"], "unchanged")
        self.assert_private_receipts_cleaned()

    def test_wrong_head_blocks_before_work_command(self):
        marker = self.base / "would-have-run"
        p = self.run_recipe("touch", marker, head="0" * len(self.head))
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertFalse(marker.exists())
        self.assert_private_receipts_cleaned()

    def test_failed_work_command_still_runs_comparison(self):
        p = self.run_recipe("sh", "-c", "printf 'changed' > source.txt; exit 7")
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("work command exited 7", p.stderr)
        self.assertEqual(json.loads(p.stdout)["status"], "changed")
        self.assert_private_receipts_cleaned()

    def test_postflight_rejects_branch_transition(self):
        p = self.run_recipe("git", "switch", "-qc", "unexpected")
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("postflight failed", p.stderr)
        self.assertEqual(p.stdout, "")
        self.assert_private_receipts_cleaned()

    def test_temp_root_inside_checkout_rejected(self):
        inside = self.repo / "inside"
        inside.mkdir()
        marker = self.base / "would-have-run"
        p = self.run_recipe("touch", marker, env=dict(self.env, TMPDIR=str(inside)))
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("outside both checkout roots", p.stderr)
        self.assertFalse(marker.exists())
        self.assertEqual(list(inside.iterdir()), [])
        self.assert_private_receipts_cleaned()

    def test_cli_inside_checkout_rejected(self):
        unsafe = self.repo / "treecustody"
        unsafe.write_bytes(self.cli.read_bytes())
        unsafe.chmod(0o755)
        marker = self.base / "would-have-run"
        p = self.run_recipe("touch", marker, env=dict(self.env, TREECUSTODY=str(unsafe)))
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("outside both checkout roots", p.stderr)
        self.assertFalse(marker.exists())
        self.assert_private_receipts_cleaned()

    def test_work_command_umask_is_not_changed(self):
        p = self.run_recipe("sh", "-c", "umask")
        self.assertEqual(p.returncode, 0, p.stderr)
        expected = subprocess.check_output(["sh", "-c", "umask"], text=True).strip()
        self.assertIn(expected, p.stderr.splitlines())
        self.assert_private_receipts_cleaned()


class PackageMetadata(unittest.TestCase):
    def test_project_entrypoint_and_version(self):
        project = tomllib.loads((BASE / "pyproject.toml").read_text())["project"]
        self.assertEqual(project["version"], __version__)
        self.assertEqual(project["dependencies"], [])
        self.assertEqual(project["scripts"]["treecustody"], "treecustody.__main__:main")
        result = subprocess.run([sys.executable, "-B", "-m", "treecustody", "--version"],
                                cwd=BASE, env=CLEAN_ENV, capture_output=True,
                                text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), f"TreeCustody {__version__}")


if __name__ == "__main__":
    unittest.main()
