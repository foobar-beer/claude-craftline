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
# worktree (the live checkout) or any path inside it, resolving symlinks first, so a wrong task id or a bad
# scratch root can never delete or dirty the checkout the implementer was pointed at.
#
# Flags:
#   --repo <path>     the git repo to attach the worktree to (default: current directory)
#   --base <ref>      the branch to build off, fetched from origin first (default: main)
#   --scratch <dir>   the root the worktree is created under (default: $CRAFTLINE_WORKTREE_ROOT)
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
EOF
    exit 2
}

# Resolve a path to its absolute canonical form, resolving symlinks, without requiring it to exist yet.
# The deepest existing ancestor is resolved with pwd -P, then the still-missing tail is re-appended, so a
# scratch root that does not exist yet does not make this fail.
canon() {
    local p="$1" tail=""
    while [ ! -e "$p" ]; do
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
    git -C "$REPO" rev-parse --git-dir >/dev/null 2>&1 || die "not a git repo: $REPO"
    REPO=$(git -C "$REPO" rev-parse --show-toplevel 2>/dev/null) || REPO=$(canon "$REPO")
}

# Refuse a worktree path that is the live checkout or anywhere inside it. Both arguments are already
# canonical. Each refusal is a single tagged line so the test can strip the guard and prove it has teeth.
refuse_if_live() {
    local wt_abs="$1" live="$2" verb="$3"
    [ "$wt_abs" != "$live" ] || die "refusing to $verb the live checkout: $live"  # [live-guard]
    case "$wt_abs/" in "$live"/*) die "refusing to $verb a path inside the live checkout: $wt_abs" ;; esac  # [live-guard]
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

    # Only remove a path git actually knows as a linked worktree of this repo.
    if ! git -C "$REPO" worktree list --porcelain | grep -Fxq "worktree $wt_abs"; then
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
