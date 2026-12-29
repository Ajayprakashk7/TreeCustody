# TreeCustody

**Know which checkout your coding agent actually touched.**

A zero-dependency, local Git receipt utility that captures explicit checkout identity, staged index records, and raw working-file byte hashes before and after a coding session. Unlike a branch name or a clean/dirty indicator, a receipt can distinguish separate worktrees sharing a Git common directory and two different edits with the same HEAD and dirty status.

TreeCustody is a diagnostic, not a sandbox, signature, or permission gate. It never changes a checkout. No credentials, AI API, cloud service, or install required.

## Quick start

Targets trusted local Git 2.35+ and Python 3.11+ on Unix-like systems with directory descriptors and no-follow support; minimum-version compatibility is not yet qualified. The revised 23-test suite and demo passed on macOS arm64 (Git 2.50.0 / Python 3.14.3) and Linux x86_64 (Git 2.56.1 / Python 3.12.16). Windows is not supported. Run from this source directory.

```sh
python3 -B -m treecustody --help
sh examples/demo.sh
```

Example with an existing **trusted** checkout (the two receipt files must be outside that checkout):

```sh
REPO=/absolute/path/to/checkout
umask 077
RECEIPTS=$(mktemp -d) # Keep receipts private and outside your checkout.
python3 -B -m treecustody snapshot --repo "$REPO" --expect-root "$REPO" \
  --expect-branch refs/heads/main > "$RECEIPTS/before.json"
# Perform intended work only after a successful snapshot, then:
python3 -B -m treecustody snapshot --repo "$REPO" --expect-root "$REPO" \
  --expect-branch refs/heads/main > "$RECEIPTS/after.json"
python3 -B -m treecustody compare "$RECEIPTS/before.json" "$RECEIPTS/after.json"
```

If your shell exports any GIT_* variables (including GIT_PAGER), use a clean shell without them. Use Python's -B flag as shown to avoid creating bytecode caches if this source directory happens to be inside the checkout.

Use the *expected* checkout and branch from your task contract, not a branch inferred from the observed checkout. Optionally specify `--expect-head FULL_SHA` for exact initial commit. Use different expected HEAD values for an intentional commit transition. If a snapshot exits nonzero, never treat its output as a valid receipt. For a deliberate detached worktree use `--expect-branch DETACHED --expect-head FULL_SHA`; the expected full commit is mandatory in this mode.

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

v0.2.1 is an early open-source release. No popularity, uniqueness or production-readiness claim. Licensed under [MIT](LICENSE). See [DESIGN.md](DESIGN.md) for related projects and the narrower scope.
