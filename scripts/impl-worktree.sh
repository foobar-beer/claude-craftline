#!/usr/bin/env bash
# impl-worktree.sh - create and remove the per-task linked worktree an implementer builds in.
#
# The implementer agent builds one task in its own linked git worktree, never in the shared live checkout,
# so two independent tasks never collide on one branch and the live tree is never left dirty. This helper
# makes that reliable. It has two subcommands:
#
#   create <task-id>   add a linked worktree under the scratch root, on a fresh branch off origin/<base>
#   remove <task-id>   remove that worktree after the push, then prune
#
# The worktree lives at <scratch>/craftline-wt-<task-id>. Both subcommands refuse to touch the repo's main
# worktree (the live checkout) or any path inside it. The scratch path is made safe by construction before
# it is ever used. A '.' or '..' path component is rejected outright. A symlink component in the part that
# does not exist yet is refused rather than followed. The part that does exist is resolved to its real path
# with symlinks collapsed. So a wrong task id, a traversal or a symlink cannot steer the worktree into the
# checkout the implementer was pointed at.
#
# Flags:
#   --repo <path>     the git repo to attach the worktree to (default: current directory)
#   --base <ref>      the branch to build off, fetched from origin first (default: main)
#   --scratch <dir>   the root the worktree is created under (default: $CRAFTLINE_WORKTREE_ROOT).
#                     An absolute path with no '.' or '..' component. The default '.' repo is fine for
#                     --repo; the scratch root has no legitimate use for '.' or '..' so both are rejected.
#
# Exit status is nonzero on any refusal or failure, so a caller can gate on it.
set -euo pipefail

PROG="impl-worktree.sh"

die() {
    echo "$PROG: $*" >&2
    exit 1
}

usage() {
    cat >&2 <<'EOF'
usage:
  impl-worktree.sh create <task-id> [--repo <path>] [--base <ref>] [--scratch <dir>]
  impl-worktree.sh remove <task-id> [--repo <path>] [--scratch <dir>]

The scratch root must not contain a '.' or '..' path component.
EOF
    exit 2
}

# Reject a '.' or '..' path component before any resolution or mkdir, so a traversal cannot walk the
# worktree out of its scratch root and back into the live checkout. Wrapping the path in slashes catches a
# component at either end. A name that merely contains dots, like "foo..bar", is left alone. With
# strict=yes a '.' component is rejected too; the scratch root passes strict, --repo does not so its
# default of "." keeps working.
reject_traversal() {
    local label="$1" path="$2" strict="$3"
    case "/$path/" in */../*) die "invalid $label: a '..' path component is not allowed: $path" ;; esac  # [guard]
    [ "$strict" != yes ] || case "/$path/" in */./*) die "invalid $label: a '.' path component is not allowed: $path" ;; esac  # [guard]
}

# Resolve a path to its absolute, symlink-free canonical form without requiring it to exist yet. The
# deepest existing ancestor is resolved with pwd -P, which collapses every symlink in the part that exists.
# The part that does not exist yet is appended verbatim, so a component there that is a symlink (a dangling
# one, which -e treats as absent) is refused rather than silently followed by a later mkdir.
canon() {
    local p="$1" tail=""
    while [ ! -e "$p" ]; do
        [ ! -L "$p" ] || die "refusing a symlink path component: $p"  # [guard]
        tail="/$(basename "$p")$tail"
        local up
        up=$(dirname "$p")
        [ "$up" = "$p" ] && break
        p="$up"
    done
    local base
    base=$(cd "$p" 2>/dev/null && pwd -P) || die "cannot resolve path: $1"
    echo "${base}${tail}"
}

# The repo's main worktree, the live checkout this helper must never remove or dirty. The porcelain line is
# "worktree <path>"; take the whole remainder after the prefix so a path containing spaces survives intact.
main_worktree() {
    local repo="$1"
    git -C "$repo" worktree list --porcelain | awk '/^worktree /{sub(/^worktree /, ""); print; exit}'
}

# A task id steers a filesystem path, so reject anything that could escape the scratch root.
validate_task() {
    local task="$1"
    [ -n "$task" ] || die "empty task id"
    case "$task" in
        -*) die "invalid task id (leading dash): $task" ;;
        */*) die "invalid task id (contains a slash): $task" ;;
        *..*) die "invalid task id (contains '..'): $task" ;;
    esac
}

parse_common() {
    REPO="."
    BASE="main"
    SCRATCH="${CRAFTLINE_WORKTREE_ROOT:-}"
    local want_base="$1"; shift
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --repo) REPO="${2:-}"; shift 2 ;;
            --base) [ "$want_base" = "yes" ] || die "remove takes no --base"; BASE="${2:-}"; shift 2 ;;
            --scratch) SCRATCH="${2:-}"; shift 2 ;;
            *) die "unknown flag: $1" ;;
        esac
    done
    [ -n "$SCRATCH" ] || die "no scratch root: pass --scratch <dir> or set CRAFTLINE_WORKTREE_ROOT"
    # Make both inputs safe before anything touches the filesystem. The scratch root is strict (no '.' and
    # no '..'); --repo rejects '..' but keeps its bare '.' default.
    reject_traversal "--scratch" "$SCRATCH" yes
    reject_traversal "--repo" "$REPO" no
    git -C "$REPO" rev-parse --git-dir >/dev/null 2>&1 || die "not a git repo: $REPO"
    REPO=$(git -C "$REPO" rev-parse --show-toplevel 2>/dev/null) || REPO=$(canon "$REPO")
}

# Refuse a worktree path that is the live checkout or anywhere inside it. Both arguments are already
# canonical, so this textual check is exact. Each refusal is a single tagged line, so the test can strip
# the guards and prove they have teeth.
refuse_if_live() {
    local wt_abs="$1" live="$2" verb="$3"
    [ "$wt_abs" != "$live" ] || die "refusing to $verb the live checkout: $live"  # [guard]
    case "$wt_abs/" in "$live"/*) die "refusing to $verb a path inside the live checkout: $wt_abs" ;; esac  # [guard]
}

cmd_create() {
    local task="$1"; shift
    validate_task "$task"
    parse_common yes "$@"
    local wt="$SCRATCH/craftline-wt-$task"
    local wt_abs; wt_abs=$(canon "$wt")
    local live; live=$(canon "$(main_worktree "$REPO")")

    # Guard before touching the filesystem, so a scratch root inside the live checkout is refused before
    # any directory is created.
    refuse_if_live "$wt_abs" "$live" "create"
    [ ! -e "$wt_abs" ] || die "path already exists, not clobbering: $wt_abs"

    mkdir -p "$SCRATCH"
    git -C "$REPO" fetch origin >/dev/null 2>&1 || die "git fetch origin failed in $REPO"

    # Branch per task. Reuse the branch on a resume. Create it from origin/<base> the first time.
    if git -C "$REPO" show-ref --verify --quiet "refs/heads/$task"; then
        git -C "$REPO" worktree add "$wt_abs" "$task" >&2
    else
        git -C "$REPO" worktree add "$wt_abs" -b "$task" "origin/$BASE" >&2
    fi
    # Print the worktree path on stdout so a caller can cd into it.
    echo "$wt_abs"
}

cmd_remove() {
    local task="$1"; shift
    validate_task "$task"
    parse_common no "$@"
    local wt="$SCRATCH/craftline-wt-$task"
    local wt_abs; wt_abs=$(canon "$wt")
    local live; live=$(canon "$(main_worktree "$REPO")")

    # The core guard. Never remove or dirty the live checkout.
    refuse_if_live "$wt_abs" "$live" "remove"

    # Only remove a path git actually knows as a linked worktree of this repo. Without grep -q, which would
    # stop at the first match and let pipefail count git's SIGPIPE as "not registered".
    if ! git -C "$REPO" worktree list --porcelain | grep -Fx "worktree $wt_abs" >/dev/null; then
        die "not a registered worktree of $REPO: $wt_abs"
    fi

    git -C "$REPO" worktree remove "$wt_abs" >&2
    git -C "$REPO" worktree prune >&2
    echo "removed $wt_abs" >&2
}

main() {
    [ "$#" -ge 1 ] || usage
    local sub="$1"; shift
    case "$sub" in
        create) [ "$#" -ge 1 ] || usage; cmd_create "$@" ;;
        remove) [ "$#" -ge 1 ] || usage; cmd_remove "$@" ;;
        -h|--help|help) usage ;;
        *) die "unknown subcommand: $sub" ;;
    esac
}

main "$@"
