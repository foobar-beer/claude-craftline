#!/usr/bin/env bash
# test_impl_worktree.sh - prove the implementer worktree helper isolates two independent tasks and never
# clobbers the live checkout.
#
# The check builds two independent tasks and asserts the isolation invariants an implementer relies on:
#   1. each task's branch carries only its own change, never the other task's
#   2. the shared live checkout is left clean, never dirty
#   3. every worktree the helper created is removed afterwards
#
# To prove the isolation assertions have teeth, the test runs them against two builders. The worktree
# builder uses scripts/impl-worktree.sh and must PASS all three invariants. The shared builder is the naive
# approach the helper replaces (both tasks edited in one checkout on one branch) and must VIOLATE them,
# which demonstrates the check would catch a real collision rather than pass vacuously.
#
# The guard assertions prove the helper refuses to remove or dirty the live checkout, however the scratch
# path is dressed up: inside live, equal to live, through a '..' that walks back into live, through a
# symlink into live, through a dangling symlink, while still allowing a sibling whose name only shares a
# prefix. The mutation scenario strips the guard lines from a copy of the helper and asserts the guard
# assertions then FAIL, so a guard test that would still pass with the guards gone cannot slip through.
#
# Everything runs in throwaway git repos under a scratch dir, never a real product repo.
#
# Scenarios (IMPL_WT_SCENARIO):
#   full  (default)  run every phase. Exit 0 = green.
#   red              apply the isolation invariants to the shared build only. Exit nonzero = RED on purpose.
#   green            apply the isolation invariants to the worktree build only. Exit 0 = green.
#   guard            assert the helper refuses to remove or dirty the live checkout. Exit 0 = green.
#   mutation         strip the guards and assert the guard assertions then fail. Exit 0 = green.
#   space            assert the guard holds when the live path contains a space. Exit 0 = green.
#   resume           assert create reuses an existing task branch. Exit 0 = green.
set -uo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
HELPER="$HERE/../scripts/impl-worktree.sh"
SCENARIO="${IMPL_WT_SCENARIO:-full}"

[ -x "$HELPER" ] || { echo "FAIL: helper not executable: $HELPER" >&2; exit 1; }

CLEAN=()
cleanup() { local d; for d in "${CLEAN[@]:-}"; do [ -n "$d" ] && rm -rf "$d"; done; }
trap cleanup EXIT

# Stand up a throwaway repo under $1 (a fresh temp dir by default), with an origin so origin/main resolves
# the way the helper expects. Sets REMOTE, LIVE, SCRATCH.
setup_repo() {
    local root="${1:-}"
    if [ -z "$root" ]; then
        root=$(mktemp -d "${TMPDIR:-/tmp}/implwt.XXXXXX")
        CLEAN+=("$root")
    fi
    REMOTE="$root/remote.git"
    LIVE="$root/live"
    SCRATCH="$root/scratch"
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
    # Leave an untracked file behind so the live tree is not clean.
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

# A call that MUST be refused. ok is set to 1 if the helper allowed it instead.
expect_refused() {
    local desc="$1"; shift
    if "$@" >/dev/null 2>&1; then
        echo "  guard failed: $desc was not refused" >&2
        return 1
    fi
    return 0
}

# A call that MUST be allowed. ok is set to 1 if the helper refused it (a false refusal).
expect_allowed() {
    local desc="$1"; shift
    if ! "$@" >/dev/null 2>&1; then
        echo "  guard failed: $desc was wrongly refused" >&2
        return 1
    fi
    return 0
}

# The guard. The helper must never remove or dirty the live checkout, however it is pointed, while still
# serving a legitimate sibling. Uses $HELPER, so the mutation scenario can point it at a stripped copy.
# Returns 0 only when every refusal fires, the one allowed case works and the live checkout survives.
assert_guard() {
    local ok=0 before after

    before=$(git -C "$LIVE" rev-parse HEAD)

    # A scratch root inside the live checkout. mkdir it so the path exists, then the helper must refuse.
    mkdir -p "$LIVE/nested"
    expect_refused "remove with a scratch root inside the live checkout" \
        "$HELPER" remove anything --repo "$LIVE" --scratch "$LIVE/nested" || ok=1
    expect_refused "create with a scratch root inside the live checkout" \
        "$HELPER" create inside --repo "$LIVE" --scratch "$LIVE/nested" || ok=1
    # The helper must have put nothing in it, so the empty scaffolding dir removes cleanly.
    rmdir "$LIVE/nested" 2>/dev/null || { echo "  guard failed: the helper populated a path inside the live checkout" >&2; ok=1; }

    # A scratch root equal to the live checkout itself.
    expect_refused "create with a scratch root equal to the live checkout" \
        "$HELPER" create eq --repo "$LIVE" --scratch "$LIVE" || ok=1

    # A symlink pointing into the live checkout. The guard resolves it before comparing.
    ln -s "$LIVE" "$SCRATCH/link-to-live"
    expect_refused "create through a symlink into the live checkout" \
        "$HELPER" create viasym --repo "$LIVE" --scratch "$SCRATCH/link-to-live" || ok=1

    # A '..' that walks through a non-existent directory back into the live checkout. This is the round
    # three regression. It must be refused by construction, never resolved and planted.
    local parent nx
    parent=$(dirname "$LIVE")
    nx="$parent/does-not-exist"
    expect_refused "create through a '..' that walks back into the live checkout" \
        "$HELPER" create dotdot --repo "$LIVE" --scratch "$nx/../$(basename "$LIVE")/sub" || ok=1

    # A '..' that stays safely outside the live checkout. Because '..' is rejected outright, this is
    # refused too, which is the documented restriction, not a false refusal on a path that could clobber.
    expect_refused "create through a '..' that stays outside the live checkout" \
        "$HELPER" create dotdotout --repo "$LIVE" --scratch "$parent/elsewhere/../somewhere" || ok=1

    # A dangling symlink as the scratch root. -e treats it as absent, so the guard must catch it with -L
    # and refuse it, never leave it for mkdir to stumble over.
    ln -s "$LIVE/ghost" "$SCRATCH/dangling"
    expect_refused "create through a dangling symlink scratch root" \
        "$HELPER" create dangle --repo "$LIVE" --scratch "$SCRATCH/dangling" || ok=1

    # An unregistered worktree path. remove must refuse rather than improvise.
    expect_refused "remove of an unregistered worktree path" \
        "$HELPER" remove never-made --repo "$LIVE" --scratch "$SCRATCH" || ok=1

    # A sibling at the same parent whose name only shares the live prefix (live-x, not live). This MUST be
    # allowed, never a false refusal from a sloppy prefix match. Create it, then remove it clean.
    local sib_scratch="${LIVE}-x"
    mkdir -p "$sib_scratch"
    expect_allowed "create under a prefix-sibling of the live checkout" \
        "$HELPER" create sib --repo "$LIVE" --scratch "$sib_scratch" || ok=1
    "$HELPER" remove sib --repo "$LIVE" --scratch "$sib_scratch" >/dev/null 2>&1

    # The live checkout must be exactly as it started: no new worktree inside it, clean, HEAD unmoved.
    local worktrees
    worktrees=$(git -C "$LIVE" worktree list --porcelain | grep -c '^worktree ')
    if [ "$worktrees" -ne 1 ]; then
        echo "  guard failed: $worktrees worktrees exist, expected only the live checkout" >&2
        ok=1
    fi
    after=$(git -C "$LIVE" rev-parse HEAD)
    if [ "$before" != "$after" ] || [ -n "$(git -C "$LIVE" status --porcelain)" ]; then
        echo "  guard failed: the live checkout was moved or dirtied" >&2
        ok=1
    fi

    return "$ok"
}

# Build a copy of the helper with every guard line stripped, for the mutation scenario.
make_mutant() {
    local mut="$1"
    grep -v '# \[guard\]' "$HELPER" > "$mut"
    chmod +x "$mut"
}

# The guard holds when the live checkout path contains a space (the awk field-splitting bug). Returns 0
# only when create refuses to plant inside the spaced live checkout and leaves it clean.
assert_space_path() {
    local root base live remote scratch ok=0
    root=$(mktemp -d "${TMPDIR:-/tmp}/implwt.XXXXXX")
    CLEAN+=("$root")
    base="$root/sp ace"
    mkdir -p "$base"
    remote="$base/remote.git"
    live="$base/live"
    scratch="$base/scratch"
    git init -q --bare "$remote"
    git clone -q "$remote" "$live" 2>/dev/null
    git -C "$live" config user.email t@example.com
    git -C "$live" config user.name tester
    echo base > "$live/base.txt"
    git -C "$live" add base.txt
    git -C "$live" commit -q -m "base"
    git -C "$live" branch -M main
    git -C "$live" push -q -u origin main
    mkdir -p "$scratch"

    expect_refused "create inside a live checkout whose path contains a space" \
        "$HELPER" create spacetask --repo "$live" --scratch "$live/nested" || ok=1
    if [ -n "$(git -C "$live" status --porcelain)" ]; then
        echo "  space-path guard failed: the spaced live checkout was dirtied" >&2
        ok=1
    fi
    return "$ok"
}

# create must reuse an existing task branch on a resume, carrying its earlier commit.
assert_resume() {
    local w1 w2 ok=0
    setup_repo
    w1=$("$HELPER" create rtask --repo "$LIVE" --scratch "$SCRATCH")
    echo one > "$w1/r.txt"
    git -C "$w1" add r.txt
    git -C "$w1" commit -q -m "rtask: add r.txt"
    "$HELPER" remove rtask --repo "$LIVE" --scratch "$SCRATCH" >/dev/null 2>&1

    if ! w2=$("$HELPER" create rtask --repo "$LIVE" --scratch "$SCRATCH"); then
        echo "  resume failed: create did not reuse the existing branch" >&2
        return 1
    fi
    # Without -q, because grep would stop at the first match and pipefail would count git's SIGPIPE as a failure.
    if ! git -C "$w2" log --oneline | grep "rtask: add r.txt" >/dev/null; then
        echo "  resume failed: the reused worktree is missing the branch commit" >&2
        ok=1
    fi
    "$HELPER" remove rtask --repo "$LIVE" --scratch "$SCRATCH" >/dev/null 2>&1
    return "$ok"
}

run_green() {
    setup_repo
    build_worktree
    assert_isolation task-a task-b
}

run_shared_teeth() {
    setup_repo
    build_shared
    if assert_isolation "$BR_A" "$BR_B"; then
        echo "FAIL: the shared build passed the invariants, so the check proves nothing" >&2
        return 1
    fi
    return 0
}

run_guard() {
    setup_repo
    assert_guard
}

run_mutation() {
    setup_repo
    local mut="$SCRATCH/../impl-worktree.mutant.sh"
    make_mutant "$mut"
    local saved="$HELPER"
    HELPER="$mut"
    if assert_guard >/dev/null 2>&1; then
        HELPER="$saved"
        echo "FAIL: the guard assertions still passed with the guards stripped, so they have no teeth" >&2
        return 1
    fi
    HELPER="$saved"
    return 0
}

case "$SCENARIO" in
    green)
        if run_green; then echo "GREEN: two tasks built in isolated worktrees, all invariants hold"; exit 0; fi
        echo "FAIL: worktree build did not isolate" >&2; exit 1
        ;;
    red)
        setup_repo
        build_shared
        echo "RED check: applying the isolation invariants to the naive shared build" >&2
        if assert_isolation "$BR_A" "$BR_B"; then
            echo "FAIL: the shared build passed the invariants, so the check has no teeth" >&2; exit 1
        fi
        echo "RED as expected: the invariants caught the shared-tree collision" >&2; exit 3
        ;;
    guard)
        if run_guard; then echo "GREEN: the helper refuses to remove or dirty the live checkout"; exit 0; fi
        echo "FAIL: the live-checkout guard did not hold" >&2; exit 1
        ;;
    mutation)
        if run_mutation; then echo "GREEN: stripping the guards makes the guard assertions fail, so they have teeth"; exit 0; fi
        exit 1
        ;;
    space)
        if assert_space_path; then echo "GREEN: the guard holds when the live path contains a space"; exit 0; fi
        echo "FAIL: the space-path guard did not hold" >&2; exit 1
        ;;
    resume)
        if assert_resume; then echo "GREEN: create reuses an existing task branch on a resume"; exit 0; fi
        echo "FAIL: the resume path did not work" >&2; exit 1
        ;;
    full)
        fail=0
        run_green || { echo "FAIL: worktree build did not isolate two independent tasks" >&2; fail=1; }
        run_shared_teeth || fail=1
        run_guard || { echo "FAIL: the live-checkout guard did not hold" >&2; fail=1; }
        run_mutation || fail=1
        assert_space_path || { echo "FAIL: the space-path guard did not hold" >&2; fail=1; }
        assert_resume || { echo "FAIL: the resume path did not work" >&2; fail=1; }
        if [ "$fail" -ne 0 ]; then echo "FAIL: one or more phases failed" >&2; exit 1; fi
        echo "PASS: isolation holds and has teeth; the live-checkout guard holds against spaces and symlinks and has teeth; the resume path works"
        exit 0
        ;;
    *)
        echo "unknown IMPL_WT_SCENARIO: $SCENARIO" >&2
        exit 2
        ;;
esac
