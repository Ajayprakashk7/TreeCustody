import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import shutil
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
from io import StringIO
from types import SimpleNamespace
from treecustody import __main__ as tc

BASE = Path(__file__).resolve().parents[1]
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV["PYTHONDONTWRITEBYTECODE"] = "1"


class Cases(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ENV, clear=True))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.r = self.base / "repo"
        self.r.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Fixture")
        (self.r / "a").write_bytes(b"a")
        self.git("add", "a")
        self.git("commit", "-qm", "initial")

    def git(self, *args, repo=None):
        return subprocess.check_output(["git", "-C", str(repo or self.r), *args], env=ENV).strip()

    def cli(self, *args, env=None):
        p = subprocess.run([sys.executable, "-m", "treecustody", *map(str,args)], cwd=BASE,
                           env=env or ENV, capture_output=True, timeout=5)
        return p.returncode, json.loads(p.stdout), p.stderr

    def snap(self, *args, repo=None, expected=None, env=None):
        return self.cli("snapshot", "--repo", repo or self.r, "--expect-root", expected or self.r,
                        "--expect-branch", "refs/heads/main", *args, env=env)

    def capture(self, path, *args):
        code, obj, err = self.snap(*args)
        self.assertEqual(code, 0, (obj, err))
        path.write_text(json.dumps(obj))
        return obj

    def test_clean_same_and_privacy(self):
        a, b = self.base / "a.json", self.base / "b.json"
        self.capture(a)
        self.capture(b)
        self.assertNotIn(str(self.r), a.read_text())
        self.assertEqual(self.cli("compare", a, b, "--json")[0], 0)

    def test_changes_and_raw_bytes(self):
        a, b = self.base / "a.json", self.base / "b.json"
        self.capture(a)
        (self.r / "a").write_bytes(b"stage")
        self.git("add", "a")
        (self.r / "a").write_bytes(b"work")
        (self.r / "a").chmod(0o755)
        (self.r / "new space\ttab\nline-é").write_text("test")
        self.capture(b, "--show-paths")
        self.assertEqual(self.cli("compare", a, b)[0], 1)
        (self.r / "a").unlink()
        self.capture(b)
        self.assertEqual(self.cli("compare", a, b)[0], 1)

    def test_unstaged_file_to_directory_preserves_missing_and_new_paths(self):
        before, after = self.base / "before.json", self.base / "after.json"
        head = self.git("rev-parse", "HEAD").decode()
        self.capture(before, "--expect-head", head, "--show-paths")
        (self.r / "a").unlink()
        (self.r / "a").mkdir()
        (self.r / "a/child").write_text("new")
        result = self.capture(after, "--expect-head", head, "--show-paths")
        rows = {entry["path"]: entry for entry in result["entries"]}
        self.assertIsNotNone(rows["a"]["index"])
        self.assertIsNone(rows["a"]["working"])
        self.assertIsNone(rows["a/child"]["index"])
        self.assertEqual(rows["a/child"]["working"]["sha256"], hashlib.sha256(b"new").hexdigest())
        code, diff, err = self.cli("compare", before, after)
        self.assertEqual(code, 1, (diff, err))
        changes = {entry["path_id"]: entry["changes"] for entry in diff["path_changes"]}
        self.assertEqual(changes, {hashlib.sha256(b"a").hexdigest(): ["presence"],
                                   hashlib.sha256(b"a/child").hexdigest(): ["added"]})

    def test_unstaged_directory_to_file_preserves_missing_and_new_paths(self):
        before, after = self.base / "before.json", self.base / "after.json"
        (self.r / "dir").mkdir()
        (self.r / "dir/b").write_text("old")
        (self.r / "dir/c").write_text("also old")
        self.git("add", "dir")
        self.git("commit", "-qm", "add directory")
        head = self.git("rev-parse", "HEAD").decode()
        self.capture(before, "--expect-head", head, "--show-paths")
        (self.r / "dir/b").unlink()
        (self.r / "dir/c").unlink()
        (self.r / "dir").rmdir()
        (self.r / "dir").write_text("new")
        result = self.capture(after, "--expect-head", head, "--show-paths")
        rows = {entry["path"]: entry for entry in result["entries"]}
        self.assertIsNotNone(rows["dir/b"]["index"])
        self.assertIsNone(rows["dir/b"]["working"])
        self.assertIsNone(rows["dir/c"]["working"])
        self.assertEqual(rows["dir"]["working"]["sha256"], hashlib.sha256(b"new").hexdigest())
        code, diff, err = self.cli("compare", before, after)
        self.assertEqual(code, 1, (diff, err))
        changes = {entry["path_id"]: entry["changes"] for entry in diff["path_changes"]}
        self.assertEqual(changes, {hashlib.sha256(b"dir/b").hexdigest(): ["presence"],
                                   hashlib.sha256(b"dir/c").hexdigest(): ["presence"],
                                   hashlib.sha256(b"dir").hexdigest(): ["added"]})

    def test_file_directory_transition_does_not_allow_embedded_repo_or_symlink(self):
        (self.r / "a").unlink()
        (self.r / "a").mkdir()
        self.git("init", "-qb", "embedded", str(self.r / "a"))
        self.assertEqual(self.snap()[0], 2)
        # A symlink in place of a tracked file or tracked path's directory
        # ancestor remains forbidden even if it points inside the checkout.
        shutil.rmtree(self.r / "a")
        (self.r / "target").mkdir()
        (self.r / "a").symlink_to(self.r / "target", target_is_directory=True)
        self.assertEqual(self.snap()[0], 2)
        (self.r / "a").unlink()
        (self.r / "dir").mkdir()
        (self.r / "dir/old").write_text("old")
        self.git("add", "dir")
        self.git("commit", "-qm", "tracked directory")
        (self.r / "dir/old").unlink()
        (self.r / "dir").rmdir()
        (self.r / "dir").symlink_to(self.r / "target", target_is_directory=True)
        self.assertEqual(self.snap()[0], 2)
        (self.r / "dir").unlink()
        if hasattr(os, "mkfifo"):
            # A FIFO ancestor is never interpreted as a benign missing path.
            os.mkfifo(self.r / "dir")
            self.assertEqual(self.snap()[0], 2)

    def test_worktree(self):
        other = self.base / "other"
        self.git("worktree", "add", "-qb", "other", str(other))
        self.assertEqual(self.snap(repo=other)[0], 1)

    def test_identity_and_bad_repo(self):
        self.assertEqual(self.snap("--expect-head", "0"*40)[0], 1)
        self.assertEqual(self.snap("--expect-branch", "refs/heads/no")[0], 1)
        self.git("checkout", "--detach", "-q")
        self.assertEqual(self.snap()[0], 2)
        nope = self.base / "nope"; nope.mkdir()
        self.assertEqual(self.snap(repo=nope)[0], 2)
        self.git("init", "-qb", "main", str(nope))
        self.assertEqual(self.snap(repo=nope, expected=nope)[0], 2)

    def test_missing_or_noncommit_head_cannot_be_complete(self):
        ref = self.r / ".git/refs/heads/main"
        original = ref.read_bytes()
        blob = self.git("rev-parse", "HEAD:a")
        malformed = subprocess.run(
            ["git", "-C", str(self.r), "hash-object", "--literally", "-t", "commit", "-w", "--stdin"],
            input=b"not a commit payload", capture_output=True, check=True, env=ENV).stdout.strip()
        for raw in (b"0" * 40, b"1" * 40, blob, malformed):
            with self.subTest(raw=raw):
                ref.write_bytes(raw + b"\n")
                self.assertEqual(self.snap()[0], 2)
        ref.write_bytes(original)
        self.assertEqual(self.snap()[0], 0)

    def test_distinct_index_paths_cannot_share_inode(self):
        # On case-insensitive filesystems a cross-platform index may contain
        # names that resolve to the same physical working file.
        if not (self.r / "A").exists():
            self.skipTest("fixture requires case-insensitive filesystem")
        oid = self.git("rev-parse", "HEAD:a").decode()
        subprocess.run(["git", "-C", str(self.r), "update-index", "--index-info"],
                       input=f"100644 {oid} 0\tA\n".encode(), env=ENV, check=True)
        code, obj, err = self.snap("--show-paths")
        self.assertEqual(code, 2, (obj, err))
        self.assertEqual(obj["error"], "aliased-working-path")

    def test_distinct_physical_files_have_distinct_receipts(self):
        # Identical bytes are fine if the physical files are distinct.
        (self.r / "b").write_bytes(b"a")
        code, obj, err = self.snap("--show-paths")
        self.assertEqual(code, 0, (obj, err))
        self.assertEqual(len(obj["entries"]), 2)

    def test_zero_head_receipt_is_invalid(self):
        a, b = self.base / "a.json", self.base / "b.json"
        obj = self.capture(a)
        obj["identity"]["head"] = "0" * 40
        b.write_text(json.dumps(obj))
        self.assertEqual(self.cli("compare", a, b)[0], 2)

    def test_zero_index_oid_receipt_is_invalid(self):
        a, b = self.base / "a.json", self.base / "b.json"
        obj = self.capture(a)
        obj["entries"][0]["index"]["oid"] = "0" * 40
        b.write_text(json.dumps(obj))
        self.assertEqual(self.cli("compare", a, b)[0], 2)

    def test_environment(self):
        env = dict(ENV, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.foo", GIT_CONFIG_VALUE_0="SENSITIVE")
        code, obj, err = self.snap(env=env)
        self.assertEqual(code, 2)
        self.assertNotIn("SENSITIVE", str(obj) + str(err))

    def test_symlink_and_hardlink_and_special(self):
        p = self.r / "bad"
        p.symlink_to(self.base)
        self.assertEqual(self.snap()[0], 2)
        p.unlink()
        os.link(self.r / "a", p)
        self.assertEqual(self.snap()[0], 2)
        p.unlink()
        os.mkfifo(p)
        self.assertEqual(self.snap()[0], 2)

    def test_flags_and_submodule(self):
        self.git("update-index", "--assume-unchanged", "a")
        self.assertEqual(self.snap()[0], 2)
        self.git("update-index", "--no-assume-unchanged", "a")
        self.git("update-index", "--skip-worktree", "a")
        self.assertEqual(self.snap()[0], 2)
        self.git("update-index", "--no-skip-worktree", "a")
        head = self.git("rev-parse","HEAD").decode()
        self.git("update-index", "--add", "--cacheinfo", "160000", head, "sub")
        self.assertEqual(self.snap()[0], 2)

    def test_no_mutation_or_hooks(self):
        marker = self.base / "marker"
        script = self.base / "hook"
        script.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
        script.chmod(0o755)
        self.git("config", "core.fsmonitor", str(script))
        self.git("config", "filter.bad.clean", str(script))
        (self.r / ".gitattributes").write_text("a filter=bad\n")
        files = [self.r / "a", self.r / ".git/index", self.r / ".git/config", self.r / ".git/HEAD"]
        before = [hashlib.sha256(p.read_bytes()).hexdigest() for p in files]
        self.assertEqual(self.snap()[0], 0)
        self.assertEqual(before, [hashlib.sha256(p.read_bytes()).hexdigest() for p in files])
        self.assertFalse(marker.exists())

    def test_same_head_and_different_bytes(self):
        a, b = self.base / "a.json", self.base / "b.json"
        (self.r / "a").write_bytes(b"x")
        one = self.capture(a)
        (self.r / "a").write_bytes(b"y")
        two = self.capture(b)
        self.assertEqual(one["identity"], two["identity"])
        self.assertEqual(one["entries"][0]["index"], two["entries"][0]["index"])
        self.assertEqual(self.cli("compare", a, b)[1]["path_changes"][0]["changes"], ["content"])

    def test_ignore_and_nested(self):
        (self.r / ".gitignore").write_text("secret\n")
        (self.r / "secret").write_text("private")
        code, obj, _ = self.snap("--show-paths")
        self.assertEqual(code, 0)
        self.assertNotIn("secret", [r["path"] for r in obj["entries"]])
        nested = self.r / "nested"
        nested.mkdir()
        self.git("init","-qb","main",str(nested))
        self.assertEqual(self.snap()[0],2)

    def test_sparse_and_unmerged(self):
        self.git("config","core.sparseCheckout","true")
        self.assertEqual(self.snap()[0],2)
        self.git("config","--unset","core.sparseCheckout")
        oid = self.git("rev-parse","HEAD:a").decode()
        # Add explicit unmerged records to synthetic index.
        self.git("rm","--cached","a")
        subprocess.run(["git","-C",str(self.r),"update-index","--index-info"],
                       input=f"100644 {oid} 1\ta\n100644 {oid} 2\ta\n".encode(),
                       env=ENV,check=True)
        self.assertEqual(self.snap()[0],2)

    def test_file_limit_and_duplicate_entries(self):
        with (self.r / "huge").open("wb") as f:
            f.truncate(64*1024*1024+1)
        self.assertEqual(self.snap()[0],2)
        (self.r / "huge").unlink()
        a,b=self.base/"a.json",self.base/"b.json"
        obj=self.capture(a)
        obj["entries"].append(obj["entries"][0])
        b.write_text(json.dumps(obj))
        self.assertEqual(self.cli("compare",a,b)[0],2)

    def test_missing_ancestor_and_symlink_ancestor(self):
        d = self.r / "sub"; d.mkdir()
        (d / "nested").write_bytes(b"original")
        self.git("add","sub")
        (d/"nested").unlink()
        d.rmdir()
        code,obj,_=self.snap("--show-paths")
        self.assertEqual(code,0)
        self.assertIsNone(next(r for r in obj["entries"] if r["path"]=="sub/nested")["working"])
        d.symlink_to(self.base)
        self.assertEqual(self.snap()[0],2)

    def test_intent_to_add(self):
        (self.r / "empty").touch()
        self.git("add", "-N", "empty")
        self.assertEqual(self.snap()[0], 2)
        self.git("add", "empty")
        self.assertEqual(self.snap()[0], 0)

    def test_aggregate_receipt_limit(self):
        a,b = self.base/"a.json",self.base/"b.json"
        obj = self.capture(a)
        original=obj["entries"][0]
        obj["entries"] = [
            {"path_id":hashlib.sha256(str(i).encode()).hexdigest(),
             "index":original["index"],
             "working":{"sha256":"0"*64,"executable":False,"size":64*1024*1024}}
            for i in range(5)
        ]
        b.write_text(json.dumps(obj))
        self.assertEqual(self.cli("compare", a, b)[0], 2)

    def test_special_receipt_paths(self):
        a,b = self.base/"a.json",self.base/"b.json"
        self.capture(a)
        os.mkfifo(b)
        self.assertEqual(self.cli("compare", a, b)[0], 2)
        b.unlink()
        b.symlink_to(a)
        self.assertEqual(self.cli("compare", a, b)[0], 2)
        b.unlink()
        b.mkdir()
        self.assertEqual(self.cli("compare", a, b)[0], 2)

    def test_git_output_is_bounded_on_both_pipes(self):
        fake = self.base / "bin"
        fake.mkdir()
        exe = fake / "git"
        for redirect in ("", " >&2"):
            exe.write_text("#!/bin/sh\nprintf '%02048d' 0" + redirect + "\n")
            exe.chmod(0o755)
            scanner = tc.Scanner(SimpleNamespace(repo=str(self.r), expect_root=str(self.r),
                                                  expect_branch="refs/heads/main"))
            scanner.env["PATH"] = str(fake)
            with patch.object(tc, "MAX_JSON", 1024), self.assertRaisesRegex(tc.Problem, "git-output-limit"):
                scanner.git("test")

    def test_output_over_cap_is_not_reported_complete(self):
        output = {"version": 1, "status": "complete", "data": "x"*4096}
        argv = ["treecustody", "snapshot", "--repo", str(self.r),
                "--expect-root", str(self.r), "--expect-branch", "refs/heads/main"]
        stream = StringIO()
        with patch.object(sys, "argv", argv), patch.object(tc.Scanner, "run", return_value=(0, output)), \
                patch.object(tc, "MAX_JSON", 1024), redirect_stdout(stream):
            self.assertEqual(tc.main(), 2)
        self.assertEqual(json.loads(stream.getvalue())["error"], "output-limit")

    def test_directory_walk_bounds(self):
        scanner = tc.Scanner(SimpleNamespace(repo=str(self.r), expect_root=str(self.r),
                                              expect_branch="refs/heads/main"))
        scanner.walk_count = 0
        for i in range(5):
            (self.r / ("f%d" % i)).touch()
        fd = os.open(self.r, os.O_RDONLY | os.O_DIRECTORY)
        try:
            with patch.object(tc, "MAX_FILES", 1), self.assertRaisesRegex(tc.Problem, "directory-entry-limit"):
                scanner.special_scan(fd)
        finally:
            os.close(fd)

    def test_registered_second_worktree_can_snapshot(self):
        other = self.base / "other"
        self.git("worktree", "add", "-qb", "other", str(other))
        code, obj, err = self.snap("--expect-branch", "refs/heads/other", repo=other, expected=other)
        self.assertEqual(code, 0, (obj, err))
        orig = self.snap()[1]
        self.assertEqual(orig["identity"]["head"], obj["identity"]["head"])
        self.assertEqual(orig["identity"]["common_dir"], obj["identity"]["common_dir"])
        self.assertNotEqual(orig["identity"]["root"], obj["identity"]["root"])
        self.assertNotEqual(orig["identity"]["git_dir"], obj["identity"]["git_dir"])

    def test_explicit_detached_worktree(self):
        other = self.base / "detached"
        head = self.git("rev-parse", "HEAD").decode()
        self.git("worktree", "add", "-q", "--detach", str(other))
        self.assertEqual(self.snap(repo=other, expected=other)[0], 2)
        self.assertEqual(self.snap("--expect-branch", "DETACHED", repo=other, expected=other)[0], 2)
        self.assertEqual(self.snap("--expect-branch", "DETACHED", "--expect-head", "0"*40,
                                   repo=other, expected=other)[0], 1)
        opts = ("--expect-branch", "DETACHED", "--expect-head", head)
        code, obj, err = self.snap(*opts, repo=other, expected=other)
        self.assertEqual(code, 0, (obj, err))
        self.assertEqual(obj["identity"]["branch"], "DETACHED")
        a = self.base / "detached.json"
        a.write_text(json.dumps(obj))
        self.assertEqual(self.cli("compare", a, a)[0], 0)

    def test_detached_missing_commit_is_not_complete(self):
        self.git("checkout", "--detach", "-q")
        missing = "1" * 40
        (self.r / ".git/HEAD").write_text(missing + "\n")
        code, obj, err = self.snap("--expect-branch", "DETACHED", "--expect-head", missing)
        self.assertEqual(code, 2, (obj, err))

    def test_sha256_repository(self):
        sha = self.base / "sha256"
        try:
            self.git("init", "-q", "-b", "main", "--object-format=sha256", str(sha))
        except subprocess.CalledProcessError:
            self.skipTest("installed Git has no SHA-256 repository support")
        self.git("config", "user.email", "test@example.invalid", repo=sha)
        self.git("config", "user.name", "Fixture", repo=sha)
        (sha / "a").write_bytes(b"a")
        self.git("add", "a", repo=sha)
        self.git("commit", "-qm", "initial", repo=sha)
        code, obj, err = self.snap(repo=sha, expected=sha)
        self.assertEqual(code, 0, (obj, err))
        self.assertEqual(obj["identity"]["object_format"], "sha256")
        self.assertEqual(len(obj["identity"]["head"]), 64)
        self.assertEqual(len(obj["entries"][0]["index"]["oid"]), 64)

    def test_invalid_receipts(self):
        a, b = self.base / "a.json", self.base / "b.json"
        obj = self.capture(a)
        b.write_text('{"version":1,"version":1}')
        self.assertEqual(self.cli("compare", a, b)[0], 2)
        obj["version"] = 99
        b.write_text(json.dumps(obj))
        self.assertEqual(self.cli("compare", a, b)[0], 2)


if __name__ == "__main__":
    unittest.main()
