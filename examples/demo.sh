#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
# Discard the caller's harmless pager preference for noninteractive output.
unset GIT_PAGER
# Refuse redirects such as GIT_DIR or GIT_INDEX_FILE before any fixture Git
# command, not merely before the first TreeCustody invocation. Never print
# inherited variable names or values. This mirrors TreeCustody's own guard.
if ! python3 -B -c 'import os, sys; sys.exit(any(k.startswith("GIT_") for k in os.environ))'; then
  printf '%s\n' 'Demo refused inherited Git environment; use a clean shell.' >&2
  exit 2
fi
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
trap 'exit 2' HUP INT TERM
repo=$(cd "$tmp" && pwd -P)/synthetic
# Synthetic fixture only. Do not run user-configured init templates, signing
# or hooks when creating commits for the demonstration.
fixture_git() {
  git -c init.templateDir= -c core.hooksPath=/dev/null -c commit.gpgsign=false -c core.fsmonitor=false "$@"
}
fixture_git init -q -b main "$repo"
fixture_git -C "$repo" config --local user.email fixture@example.invalid
fixture_git -C "$repo" config --local user.name Fixture
printf 'original\n' > "$repo/example.txt"
fixture_git -C "$repo" add example.txt
fixture_git -C "$repo" commit -qm fixture
# The fixture creates the authorised starting revision, so we may record its
# exact commit here. Real usage takes EXPECTED_HEAD from an independent task
# contract, never from the observed agent worktree when checking it.
expected_head=$(fixture_git -C "$repo" rev-parse --verify HEAD)
snapshot() {
  python3 -B -m treecustody snapshot --repo "$repo" --expect-root "$repo" \
    --expect-branch refs/heads/main --expect-head "$expected_head"
}
snapshot > "$tmp/before.json"
snapshot > "$tmp/same.json"
python3 -B -m treecustody compare "$tmp/before.json" "$tmp/same.json"
printf 'different\n' > "$repo/example.txt"
snapshot > "$tmp/after.json"
rc=0
python3 -B -m treecustody compare "$tmp/before.json" "$tmp/after.json" || rc=$?
test "$rc" -eq 1
fixture_git -C "$repo" worktree add -qb alternate "$tmp/alternate" "$expected_head"
rc=0
python3 -B -m treecustody snapshot --repo "$tmp/alternate" --expect-root "$repo" \
  --expect-branch refs/heads/main --expect-head "$expected_head" || rc=$?
test "$rc" -eq 1
# The path and branch still match, but a new commit violates the pinned
# starting revision. A branch-only check would miss this identity mismatch.
fixture_git -C "$repo" commit -qam 'different revision'
rc=0
snapshot || rc=$?
test "$rc" -eq 1
echo "Demo PASS: unchanged=0, changed=1, wrong-checkout=1, wrong-head=1; temporary checkouts removed on exit."
