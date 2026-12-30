# TreeCustody

**Know which checkout your coding agent actually touched.**

A zero-dependency, local Git receipt utility that captures explicit checkout identity, staged index records, and raw working-file byte hashes before and after a coding session. Unlike a branch name or a clean/dirty indicator, a receipt can distinguish separate worktrees sharing a Git common directory and two different edits with the same HEAD and dirty status.

TreeCustody is a diagnostic, not a sandbox, signature, or permission gate. It never changes a checkout. No credentials, AI API, or cloud service required. Run directly from source without installation, or install the packaged CLI.

## Install and quick start

Requires trusted local Git 2.35+ and Python 3.11+ on Unix-like systems with directory descriptors and no-follow support. Windows is not supported. The minimum Git/Python combinations are targeted, not exhaustively qualified. See [test status](#status) for tested environments.

### Option A: install a local release wheel (recommended)

Download the wheel and `SHA256SUMS.txt` from the [official v0.3.0 release](https://github.com/Ajayprakashk7/TreeCustody/releases/tag/v0.3.0), or build it from the exact source revision (below). In the download directory, run `shasum -a 256 -c SHA256SUMS.txt` (macOS, or Linux `sha256sum -c SHA256SUMS.txt`); download both listed artifacts if checking the whole manifest and stop on any mismatch. Checksums detect mismatched bytes but are not independent publisher signatures. For a completely isolated install, use a virtual environment **outside** the monitored checkout. Do not install using a bare package name from an arbitrary package index; this project does not publish packages to PyPI.

```sh
python3 -m venv /absolute/path/outside/checkout/treecustody-env
. /absolute/path/outside/checkout/treecustody-env/bin/activate
python -m pip install --no-index --no-deps /absolute/path/to/treecustody-0.3.0-py3-none-any.whl
python -m pip check
treecustody --version
treecustody --help
```

### Option B: run directly from source

```sh
python3 -B -m treecustody --help
sh examples/demo.sh
```

The demo creates only temporary synthetic checkouts and exercises four distinct outcomes: unchanged (0), changed file bytes (1), different checkout sharing the starting commit (1), and a wrong commit on the correct root and branch (1). The demo itself exits 0 if all four outcomes occurred; it discards `GIT_PAGER` for noninteractive output and refuses any other inherited `GIT_*` settings before creating a fixture.

### Build release artifacts

Use a trusted checkout of this project's source. A compatible UV 0.9 installation (0.9.18 was tested) contains the build backend, so the following build can run offline. The resulting wheel has **no runtime dependencies**. Building through another standard PEP 517 frontend may acquire the declared build-only backend dependency.

```sh
uv build --offline
# dist/treecustody-0.3.0.tar.gz (source distribution)
# dist/treecustody-0.3.0-py3-none-any.whl (installable wheel)
```

The build constructs the wheel from the source distribution. To build via pip instead, use `python -m pip wheel --no-deps . -w dist` (may require network access to obtain the build backend). No installer action here publishes anything.

### Manual snapshots

The example uses values from your task contract, not values inferred from the observed checkout. Supply an absolute root, full expected ref and exact expected commit; use different expected commit values only for an intentionally authorized transition. Keep receipt files outside the checkout, private, and clean them up after reviewing the comparison.

```sh
REPO=/absolute/path/to/expected/checkout
REF=refs/heads/main
HEAD_EXPECTED=replace-with-exact-full-commit
# From a directory outside the checkout, with a temporary location
# that is also outside the checkout:
(
  umask 077
  RECEIPTS=$(mktemp -d) || exit 2
  trap 'rm -f "$RECEIPTS/before.json" "$RECEIPTS/after.json"; rmdir "$RECEIPTS"' EXIT
  trap 'exit 2' HUP INT TERM
  treecustody snapshot --repo "$REPO" --expect-root "$REPO" \
    --expect-branch "$REF" --expect-head "$HEAD_EXPECTED" > "$RECEIPTS/before.json" || exit 2
  # Insert approved work here; stop if it fails.
  treecustody snapshot --repo "$REPO" --expect-root "$REPO" \
    --expect-branch "$REF" --expect-head "$HEAD_EXPECTED" > "$RECEIPTS/after.json" || exit 2
  treecustody compare "$RECEIPTS/before.json" "$RECEIPTS/after.json"
)
```

If the path, branch or HEAD contract is wrong, don't run the work. For a deliberate detached worktree use `--expect-branch DETACHED --expect-head FULL_SHA`; the exact commit is mandatory. If your shell exports any GIT_* variables (including GIT_PAGER), use a clean shell without them. For source use, the Python `-B` flag avoids creating bytecode caches inside a checkout.

### Agent integration: fail-closed pre/post workflow

Use [examples/agent-session.sh](examples/agent-session.sh) from this repository or its source distribution. The installed `treecustody` executable must be trusted and outside both the expected and observed checkout, as must the temporary receipt directory.

Run this **from the actual working directory** of the coding agent. The recipe checks this observed root against the task's independently specified expected root. It does not change to a different checkout as a shortcut. For example, after setting the exact expected commit from the task:

```sh
# In the agent's actual intended worktree, at repository root:
TREECUSTODY=/absolute/path/outside/checkout/treecustody-env/bin/treecustody \
  sh /path/to/TreeCustody/examples/agent-session.sh \
  /absolute/path/to/expected/checkout refs/heads/feature FULL_EXPECTED_SHA -- \
  your-agent-command --your-arguments
```

This runs a trusted **no-commit** work command only after a successful snapshot. It checks the exact same root, ref and HEAD afterward, compares receipts and removes them on normal exit. It does not infer an expected ref/HEAD from observed state. Stdout is the comparison JSON (empty if pre/postflight fails); command logs go to stderr. The work command retains its original umask. The wrapper exit contract is:

| Code | Agent-session recipe |
|---:|---|
| 0 | Work command succeeded; before and after receipts match |
| 1 | Work command succeeded; receipts differ; review changes before accepting |
| 2 | Invalid arguments, preflight blocked, work command failed, postflight or comparison incomplete |

A failure after work starts does **not** undo the command or certify it. Stop and inspect the actual checkout. A return of 1 is evidence of changes, not permission or policy approval; review the content/path/identity differences separately. This is a read-only observer, not an enforcement boundary or atomic transaction. The recipe is intentionally unsuitable for commands that make commits/switch branches, concurrent writers, untrusted executables, or tasks needing automatic rollback. Use manual snapshots with independently specified expected commits for authorized commit transitions.

### Exit codes

| Code | snapshot | compare |
|---:|---|---|
| 0 | Complete, expected checkout identity | Valid receipts match |
| 1 | Expected identity mismatch | Valid receipts differ |
| 2 | Unsupported, incomplete, or error | Invalid receipt or error |

Both commands emit compact JSON. Compare requires stable regular-file receipts (no leaf symlinks, hardlinks, FIFOs or other special files); it validates schema, individual and aggregate size limits. Compare reports identity field names and changed path IDs with reasons: added/removed, index, presence, content, executable. An intentional change is still reported as a difference; the tool doesn't decide whether it was authorized. Default receipts use SHA-256 IDs for canonical root, Git directory, Git common directory and relative path bytes. They include the full ref and commit ID; use `--show-paths` only when local filename disclosure is acceptable. Compare does not expose input paths, even if present.

## Scope

- Captures staged regular-file mode/object ID and raw bytes for tracked and Git-reported nonignored untracked regular files. A missing tracked file is represented explicitly.
- Reads index inventory (including a strict, fail-closed parse of Git's diagnostic `ls-files --debug -z` output), registered checkout and HEAD through allowlisted Git queries; checks identity and inventory again. Rehashes byte content and compares file metadata in a second bounded pass. A case-only spelling change that Git does not report is not recorded as a rename. Uses directory-descriptor no-follow file reads to reduce path escape risk.
- Rejects unexpected detached, unborn or invalid/noncommit HEAD, aliases of distinct Git names onto the same physical file, arbitrary subdirectory roots, conflicts, intent-to-add, sparse or hidden index flags, submodules, symlinks, hardlinks, embedded repositories, special files, and resource-limit breaches. A conservative metadata walk also rejects unsafe entries in ignored directories; ignored regular-file bytes aren't hashed.
- Limits: 10,000 receipt paths, 40,000 directory entries, 64 levels, 64 MiB per file, 256 MiB aggregate bytes per pass, 30 seconds of cooperative scan time including Git subprocesses, 16 MiB input and output receipt limit, 16 MiB per Git output stream. Blocking filesystem operations cannot always be interrupted by the cooperative deadline.
- Exact files and directories are not protected against concurrent changes; a two-pass read is **not atomic**. Transient or reverted changes between observations may escape detection. No guarantee that a snapshot describes a single instant.
- Checks that HEAD resolves directly to a parseable commit (without replacement refs), not the entire object graph. Does not capture ignored content, Git commit contents, remotes, hooks, config content, reflogs, other checkout files, extended attributes, ownership or full permissions. No repository mutation, enforcement, network validation, or automatic remediation.

See [SECURITY.md](SECURITY.md) before sharing receipts. See [CONTRIBUTING.md](CONTRIBUTING.md) for reproducible tests and contribution scope.

## Status

v0.3.0 is the installable CLI and custody-session release. Its scope remains a local diagnostic, not a sandbox.

- Release v0.3.0: source tests, wheel build, isolated wheel installation and installed integration smoke verified on macOS arm64, Git 2.50.0, Python 3.14.3. The [public test matrix for the release commit](https://github.com/Ajayprakashk7/TreeCustody/actions/runs/52593693783) passed on Ubuntu and macOS with Python 3.11 and 3.14, including installed-wheel smoke tests. These results apply to that exact release; check the current branch CI for later revisions.
- Earlier 0.2.0 source/demo was also verified on Linux x86_64 (Git 2.56.1/Python 3.12.16). Windows is unsupported. No popularity, uniqueness or production-readiness claim. Licensed under [MIT](LICENSE). See [DESIGN.md](DESIGN.md) for related projects and the narrower scope.
