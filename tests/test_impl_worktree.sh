#!/usr/bin/env bash
# test_impl_worktree.sh - prove the implementer worktree helper isolates two independent tasks.
#
# The check builds two independent tasks and asserts the isolation invariants an implementer relies on:
#   1. each task's branch carries only its own change, never the other task's
#   2. the shared live checkout is left clean, never dirty
#   3. every worktree the helper created is removed afterwards
#
# To prove the assertions have teeth, the test runs them against two builders. The worktree builder uses
# scripts/impl-worktree.sh and must PASS all three invariants. The shared builder is the naive approach
# the helper replaces (both tasks edited in one checkout on one branch) and must VIOLATE them, which is
# what demonstrates the check would catch a real collision rather than pass vacuously.
#
# Everything runs in a throwaway git repo under a scratch dir, never a real product repo.
#
# Scenarios (IMPL_WT_SCENARIO):
#   full  (default)  run both builders and the guard checks; assert worktree isolates and shared
#                    contaminates. Exit 0 = green.
#   red              apply the isolation invariants to the shared build only. Exit nonzero = RED on purpose.
#   green            apply the isolation invariants to the worktree build only. Exit 0 = green.
#   guard            assert the helper refuses to remove or dirty the live checkout. Exit 0 = green.
set -uo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
HELPER="$HERE/../scripts/impl-worktree.sh"
SCENARIO="${IMPL_WT_SCENARIO:-full}"

[ -x "$HELPER" ] || { echo "FAIL: helper not executable: $HELPER" >&2; exit 1; }

WORK=""
cleanup() { [ -n "$WORK" ] && rm -rf "$WORK"; }
trap cleanup EXIT

# Stand up a throwaway repo with an origin, so origin/main resolves the way the helper expects.
setup_repo() {
    WORK=$(mktemp -d "${TMPDIR:-/tmp}/implwt.XXXXXX")
    REMOTE="$WORK/remote.git"
    LIVE="$WORK/live"
    SCRATCH="$WORK/scratch"
    git init -q --bare "$REMOTE"
    git clone -q "$REMOTE" "$LIVE" 2>/dev/null
    git -C "$LIVE" config user.email t@example.com
    git -C "$LIVE" config user.name tester
    echo base > "$LIVE/base.txt"
    git -C "$LIVE" add base.txt
    git -C "$LIVE" commit -q -m "base"
    git -C "$LIVE" branch -M main
    git -C "$LIVE" push -q -u origin main
    mkdir -p "$SCRATCH"
}

# Builder A: two tasks, each in its own linked worktree via the helper. Removes both afterwards.
build_worktree() {
    local wa wb
    wa=$("$HELPER" create task-a --repo "$LIVE" --base main --scratch "$SCRATCH")
    echo alpha > "$wa/a.txt"
    git -C "$wa" add a.txt
    git -C "$wa" commit -q -m "task-a: add a.txt"
    "$HELPER" remove task-a --repo "$LIVE" --scratch "$SCRATCH" >/dev/null 2>&1

    wb=$("$HELPER" create task-b --repo "$LIVE" --base main --scratch "$SCRATCH")
    echo beta > "$wb/b.txt"
    git -C "$wb" add b.txt
    git -C "$wb" commit -q -m "task-b: add b.txt"
    "$HELPER" remove task-b --repo "$LIVE" --scratch "$SCRATCH" >/dev/null 2>&1
}

# Builder B: the naive shared approach. Both tasks edited in the one live checkout, on one branch, with
# nothing cleaned up. This is the collision the helper exists to prevent.
build_shared() {
    git -C "$LIVE" checkout -q -b shared-branch origin/main
    echo alpha > "$LIVE/a.txt"
    git -C "$LIVE" add a.txt
    git -C "$LIVE" commit -q -m "task-a: add a.txt"
    echo beta > "$LIVE/b.txt"
    git -C "$LIVE" add b.txt
    git -C "$LIVE" commit -q -m "task-b: add b.txt"
    # Leave a dirty file behind and a stray mapping so the live tree is not clean.
    echo dirty > "$LIVE/leftover.txt"
    git -C "$LIVE" checkout -q main
    BR_A="shared-branch"
    BR_B="shared-branch"
}

# The invariants an implementer relies on. Returns 0 only when all three hold.
assert_isolation() {
    local br_a="$1" br_b="$2" ok=0

    local files_a files_b
    files_a=$(git -C "$LIVE" diff --name-only origin/main.."$br_a")
    files_b=$(git -C "$LIVE" diff --name-only origin/main.."$br_b")

    if ! echo "$files_a" | grep -qx a.txt || echo "$files_a" | grep -qx b.txt; then
        echo "  invariant 1 violated: branch for task-a carries [$files_a], expected only a.txt" >&2
        ok=1
    fi
    if ! echo "$files_b" | grep -qx b.txt || echo "$files_b" | grep -qx a.txt; then
        echo "  invariant 1 violated: branch for task-b carries [$files_b], expected only b.txt" >&2
        ok=1
    fi

    local dirty
    dirty=$(git -C "$LIVE" status --porcelain)
    if [ -n "$dirty" ]; then
        echo "  invariant 2 violated: live checkout is dirty:" >&2
        echo "$dirty" | sed 's/^/    /' >&2
        ok=1
    fi

    local extra
    extra=$(git -C "$LIVE" worktree list --porcelain | grep -c '^worktree ')
    if [ "$extra" -ne 1 ]; then
        echo "  invariant 3 violated: $extra worktrees remain, expected only the live checkout" >&2
        git -C "$LIVE" worktree list >&2
        ok=1
    fi

    return "$ok"
}

run_worktree_build() {
    setup_repo
    build_worktree
    BR_A=task-a
    BR_B=task-b
}

run_shared_build() {
    setup_repo
    build_shared
}

# The helper must refuse to remove or dirty the live checkout, however it is pointed. Returns 0 only when
# every refusal fires and the live checkout survives untouched.
assert_guard() {
    local ok=0 before after

    before=$(git -C "$LIVE" rev-parse HEAD)

    # Pointing the scratch root inside the live checkout: remove must refuse rather than delete into it.
    if "$HELPER" remove anything --repo "$LIVE" --scratch "$LIVE/nested" >/dev/null 2>&1; then
        echo "  guard failed: remove did not refuse a scratch root inside the live checkout" >&2
        ok=1
    fi

    # A task that was never created has no registered worktree: remove must refuse, not improvise.
    if "$HELPER" remove never-made --repo "$LIVE" --scratch "$SCRATCH" >/dev/null 2>&1; then
        echo "  guard failed: remove did not refuse an unregistered worktree path" >&2
        ok=1
    fi

    # create must refuse to plant a worktree inside the live checkout.
    if "$HELPER" create inside --repo "$LIVE" --scratch "$LIVE/nested" >/dev/null 2>&1; then
        echo "  guard failed: create did not refuse a path inside the live checkout" >&2
        ok=1
    fi

    after=$(git -C "$LIVE" rev-parse HEAD)
    if [ "$before" != "$after" ] || [ -n "$(git -C "$LIVE" status --porcelain)" ]; then
        echo "  guard failed: the live checkout was moved or dirtied by a refused call" >&2
        ok=1
    fi

    return "$ok"
}

run_guard() {
    setup_repo
}

case "$SCENARIO" in
    green)
        run_worktree_build
        if assert_isolation "$BR_A" "$BR_B"; then
            echo "GREEN: two tasks built in isolated worktrees, all invariants hold"
            exit 0
        fi
        echo "FAIL: worktree build did not isolate" >&2
        exit 1
        ;;
    red)
        run_shared_build
        echo "RED check: applying the isolation invariants to the naive shared build" >&2
        if assert_isolation "$BR_A" "$BR_B"; then
            echo "FAIL: the shared build passed the invariants, so the check has no teeth" >&2
            exit 1
        fi
        echo "RED as expected: the invariants caught the shared-tree collision" >&2
        exit 3
        ;;
    guard)
        run_guard
        if assert_guard; then
            echo "GREEN: the helper refuses to remove or dirty the live checkout"
            exit 0
        fi
        echo "FAIL: the live-checkout guard did not hold" >&2
        exit 1
        ;;
    full)
        run_worktree_build
        if ! assert_isolation "$BR_A" "$BR_B"; then
            echo "FAIL: worktree build did not isolate two independent tasks" >&2
            exit 1
        fi
        run_shared_build
        if assert_isolation "$BR_A" "$BR_B"; then
            echo "FAIL: the shared build passed the invariants, so the check proves nothing" >&2
            exit 1
        fi
        run_guard
        if ! assert_guard; then
            echo "FAIL: the live-checkout guard did not hold" >&2
            exit 1
        fi
        echo "PASS: worktree build isolates both tasks; the same invariants catch the shared-tree collision; the live-checkout guard holds"
        exit 0
        ;;
    *)
        echo "unknown IMPL_WT_SCENARIO: $SCENARIO" >&2
        exit 2
        ;;
esac
