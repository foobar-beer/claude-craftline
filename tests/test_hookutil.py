#!/usr/bin/env python3
"""Tests for the hook fail-open runner and the guards wired to it.

The unit tests exercise run_guard directly. The live tests run each enforcement hook as a subprocess, so
they prove the wiring on the real files: a crash must be loud (a named line on stderr) and open (the tool
is not blocked), and the normal allow and deny paths must still work after the refactor.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_LIB = os.path.join(_HERE, "..", "lib")
_HOOKS = os.path.join(_HERE, "..", "hooks")
sys.path.insert(0, _LIB)
import hookutil  # noqa: E402

# Every enforcement hook that fails open through run_guard.
GUARDS = [
    "no-direct-workstate-write.py",
    "no-push-to-main.py",
    "forbidden-commands.py",
    "protected-paths.py",
    "implementer-completion-gate.py",
]


def _run_guard(fn):
    """Call run_guard(fn), returning (exit_code, stderr). exit_code is None if it did not call sys.exit."""
    err = io.StringIO()
    code = None
    with contextlib.redirect_stderr(err):
        try:
            hookutil.run_guard("sample", fn)
        except SystemExit as e:
            code = e.code
    return code, err.getvalue()


def _run_hook(name, stdin_text):
    """Run a hook file as a subprocess with stdin_text, returning the CompletedProcess."""
    return subprocess.run(
        [sys.executable, os.path.join(_HOOKS, name)],
        input=stdin_text, text=True, capture_output=True, timeout=20,
    )


class TestRunGuard(unittest.TestCase):
    def test_allow_passes_through_silently(self):
        code, err = _run_guard(lambda: sys.exit(0))
        self.assertEqual(code, 0)
        self.assertEqual(err, "")

    def test_block_by_exit_2_is_not_swallowed(self):
        # A guard that blocks with exit 2 must reach the runtime as exit 2, never be caught as a crash.
        code, err = _run_guard(lambda: sys.exit(2))
        self.assertEqual(code, 2)
        self.assertEqual(err, "")

    def test_crash_is_loud_and_fails_open(self):
        def boom():
            raise ValueError("kaboom")
        code, err = _run_guard(boom)
        self.assertEqual(code, 1, "a crash must exit 1 (non-blocking error, tool proceeds)")
        self.assertIn("sample", err)
        self.assertIn("failing open", err)
        self.assertIn("kaboom", err)


class TestGuardsFailOpenLoudly(unittest.TestCase):
    def test_broken_payload_exits_one_with_named_breadcrumb(self):
        for name in GUARDS:
            with self.subTest(hook=name):
                cp = _run_hook(name, "this is not json")
                self.assertEqual(cp.returncode, 1, f"{name}: a broken payload must exit 1, not block")
                stem = name[:-3]
                self.assertIn(stem, cp.stderr, f"{name}: breadcrumb must name the hook")
                self.assertIn("failing open", cp.stderr)


class TestNormalPathsStillWork(unittest.TestCase):
    def _payload(self, tool, tool_input):
        return json.dumps({"tool_name": tool, "tool_input": tool_input})

    def test_forbidden_commands_allows_safe_command(self):
        cp = _run_hook("forbidden-commands.py",
                       self._payload("Bash", {"command": "ls -la /tmp"}))
        self.assertEqual(cp.returncode, 0)
        self.assertEqual(cp.stdout.strip(), "")

    def test_forbidden_commands_denies_rm_rf_root(self):
        cp = _run_hook("forbidden-commands.py",
                       self._payload("Bash", {"command": "rm -rf /"}))
        self.assertEqual(cp.returncode, 0)
        self.assertIn("deny", cp.stdout)


if __name__ == "__main__":
    unittest.main()
