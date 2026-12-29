#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
# A shell pager preference cannot affect this noninteractive demo.
unset GIT_PAGER
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
repo=$(cd "$tmp" && pwd -P)/synthetic
git init -q -b main "$repo"
git -C "$repo" config user.email fixture@example.invalid
git -C "$repo" config user.name Fixture
printf 'original\n' > "$repo/example.txt"
git -C "$repo" add example.txt
git -C "$repo" commit -qm fixture
snapshot() {
  python3 -m treecustody snapshot --repo "$repo" --expect-root "$repo" --expect-branch refs/heads/main
}
snapshot > "$tmp/before.json"
snapshot > "$tmp/same.json"
python3 -m treecustody compare "$tmp/before.json" "$tmp/same.json"
printf 'different\n' > "$repo/example.txt"
snapshot > "$tmp/after.json"
rc=0
python3 -m treecustody compare "$tmp/before.json" "$tmp/after.json" || rc=$?
test "$rc" -eq 1
git -C "$repo" worktree add -qb alternate "$tmp/alternate"
rc=0
python3 -m treecustody snapshot --repo "$tmp/alternate" --expect-root "$repo" --expect-branch refs/heads/main || rc=$?
test "$rc" -eq 1
echo "Demo PASS: unchanged=0, changed=1, wrong-checkout=1; temporary checkouts removed on exit."
