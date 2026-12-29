#!/bin/sh
# Run from the observed checkout root, with an explicit task contract.
# 0 unchanged; 1 differences require review; 2 blocked/failed/incomplete.
# Intended for trusted, no-commit development commands only.
set -eu

die() {
    printf 'Custody session: %s\n' "$*" >&2
    exit 2
}

[ "$#" -ge 5 ] || die "usage: agent-session.sh EXPECTED_ROOT EXPECTED_REF EXPECTED_HEAD -- COMMAND [ARGS...]"
expected_root=$1
expected_ref=$2
expected_head=$3
shift 3
[ "$1" = "--" ] || die "missing -- before command"
shift
[ "$#" -gt 0 ] || die "missing work command"
case "$expected_root" in /*) ;; *) die "expected root must be absolute" ;; esac

# Do not switch into the expected checkout: verify the observed checkout.
# Command substitution strips ALL trailing newlines. Preserve the path's
# own trailing newlines by appending a sentinel after pwd's line terminator,
# then remove exactly those two characters. Otherwise repo<newline> can
# impersonate repo in the pre/post checks while the command runs elsewhere.
observed_root=$(pwd -P && printf .) || die "cannot identify current directory"
observed_root=${observed_root%??}
expected_root=$(cd -P "$expected_root" && pwd -P && printf .) || die "expected root unavailable"
expected_root=${expected_root%??}
[ "$observed_root" != "/" ] && [ "$expected_root" != "/" ] || die "filesystem root is unsupported by this recipe"
tempbase=$(cd -P "${TMPDIR:-/tmp}" && pwd -P && printf .) || die "temporary directory unavailable"
tempbase=${tempbase%??}

# Never put receipt bytes inside either checkout.
for root in "$observed_root" "$expected_root"; do
    case "$tempbase/" in "$root/"*) die "temporary directory must be outside both checkout roots" ;; esac
done
private=$(umask 077; mktemp -d "$tempbase/treecustody.XXXXXXXXXX") || die "cannot make private receipt directory"
cleanup() {
    rm -f "$private/before.json" "$private/after.json" 2>/dev/null || :
    rmdir "$private" 2>/dev/null || printf '%s\n' 'Custody session: private directory not empty; inspect it locally.' >&2
}
trap cleanup 0
trap 'exit 2' HUP INT TERM

# Resolve the executable before starting user work. It must be trusted.
custody=$(command -v "${TREECUSTODY:-treecustody}" && printf .) || die "treecustody executable not found"
custody=${custody%??}
case "$custody" in /*) ;; *) die "use an absolute path to the installed CLI" ;; esac
custody_name=${custody##*/}
custody_dir=$(cd -P "${custody%/*}" && pwd -P && printf .) || die "CLI directory unavailable"
custody_dir=${custody_dir%??}
custody="$custody_dir/$custody_name"
[ -f "$custody" ] && [ -x "$custody" ] && [ ! -L "$custody" ] || die "use the real installed CLI executable (not a symlink)"
for root in "$observed_root" "$expected_root"; do
    case "$custody" in "$root/"*) die "install the CLI outside both checkout roots" ;; esac
done

snapshot() {
    "$custody" snapshot --repo "$observed_root" --expect-root "$expected_root" \
        --expect-branch "$expected_ref" --expect-head "$expected_head"
}

(umask 077; snapshot > "$private/before.json") || die "preflight failed; work command was not run"

# A subprocess keeps a shell builtin from changing the wrapper's cwd,
# variables, or cleanup traps. Work logs go to stderr; comparison JSON
# is the only stdout. Even if the command fails, try the postflight scan.
work_rc=0
( "$@" ) >&2 || work_rc=$?
(umask 077; snapshot > "$private/after.json") || die "postflight failed; receipt is incomplete. Work command may have changed the checkout"

compare_rc=0
"$custody" compare "$private/before.json" "$private/after.json" || compare_rc=$?
[ "$work_rc" -eq 0 ] || die "work command exited $work_rc; inspect its own output and the comparison"
case "$compare_rc" in
    0) exit 0 ;;
    1) exit 1 ;; # Differences are evidence, not permission/approval.
    *) die "receipt comparison failed" ;;
esac
