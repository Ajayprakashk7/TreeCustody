"""Verify an installed console script and recipe, using temporary Git repos."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit("usage: installed-smoke.py /absolute/path/to/treecustody")
cli = Path(sys.argv[1]).resolve()
if not cli.is_absolute() or not cli.is_file():
    raise SystemExit("installed CLI not found")
recipe = Path(__file__).resolve().parent / "agent-session.sh"
env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "PYTHONPATH"}
env["PYTHONDONTWRITEBYTECODE"] = "1"

with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp).resolve()
    repo = base / "repo"
    repo.mkdir()
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], env=env).strip()
    git("init", "-qb", "main")
    git("config", "user.email", "fixture@example.invalid")
    git("config", "user.name", "Smoke fixture")
    (repo / "example.txt").write_text("before\n")
    git("add", "example.txt")
    git("commit", "-qm", "fixture")
    head = git("rev-parse", "HEAD").decode()
    version = subprocess.check_output([str(cli), "--version"], cwd=base, env=env, text=True).strip()
    print(version)
    assert version.startswith("TreeCustody ")
    private_base = base / "private"
    private_base.mkdir()
    env.update(TREECUSTODY=str(cli), TMPDIR=str(private_base))
    command = ["sh", str(recipe), str(repo), "refs/heads/main", head, "--"]
    first = subprocess.run(command + ["true"], cwd=repo, env=env, capture_output=True, text=True)
    assert first.returncode == 0 and json.loads(first.stdout)["status"] == "unchanged", first
    second = subprocess.run(command + ["sh", "-c", "printf 'after\\n' > example.txt"],
                            cwd=repo, env=env, capture_output=True, text=True)
    assert second.returncode == 1 and json.loads(second.stdout)["status"] == "changed", second
    other = base / "other"
    git("worktree", "add", "-qb", "alternate", str(other))
    marker = base / "must-not-run"
    wrong = subprocess.run(command + ["touch", str(marker)], cwd=other, env=env,
                           capture_output=True, text=True)
    assert wrong.returncode == 2 and not marker.exists(), wrong
    # Same root and branch, but the independently pinned starting HEAD is
    # no longer current. Ensure the installed recipe does not run the work.
    git("commit", "-qam", "new revision")
    drift = subprocess.run(command + ["touch", str(marker)], cwd=repo, env=env,
                           capture_output=True, text=True)
    assert drift.returncode == 2 and not marker.exists(), drift
    assert not list(private_base.iterdir()), "receipt directory not cleaned"
    print("Installed CLI + agent-session smoke PASS (unchanged, changed, blocked wrong worktree, blocked wrong HEAD, cleanup).")
