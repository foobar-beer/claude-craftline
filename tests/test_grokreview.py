#!/usr/bin/env python3
"""Unit cover for grok-review's pure core: the no-credits guard, the prompt builder and the verdict parse.
None of these call Grok, touch a repo or spend quota. Run with: python3 tests/test_grokreview.py"""
import json
import os
import unittest
from importlib.machinery import SourceFileLoader

_HERE = os.path.dirname(os.path.abspath(__file__))
_SCRIPT = os.path.join(os.path.dirname(_HERE), "scripts", "grok-review")
gr = SourceFileLoader("grokreview", _SCRIPT).load_module()


class TestCreditsGuard(unittest.TestCase):
    def _whoami_ok(self):
        return (0, "user@example.com (Premium)")

    def _whoami_nosession(self):
        return (1, "")

    def test_api_key_refused(self):
        ok, reason = gr.credits_guard({"XAI_API_KEY": "x"}, self._whoami_ok)
        self.assertFalse(ok)
        self.assertIn("XAI_API_KEY", reason)
        self.assertIn("credits", reason)

    def test_active_session_allowed(self):
        ok, reason = gr.credits_guard({}, self._whoami_ok)
        self.assertTrue(ok)
        self.assertEqual(reason, "")

    def test_no_session_refused(self):
        ok, reason = gr.credits_guard({}, self._whoami_nosession)
        self.assertFalse(ok)
        self.assertIn("no active session", reason)

    def test_whoami_raises_refused(self):
        def boom():
            raise OSError("grok missing")
        ok, reason = gr.credits_guard({}, boom)
        self.assertFalse(ok)
        self.assertIn("could not check", reason)

    def test_api_key_refused_even_with_session(self):
        # The key wins: even a valid session must not let a metered run slip through.
        ok, _ = gr.credits_guard({"XAI_API_KEY": "x"}, self._whoami_ok)
        self.assertFalse(ok)


class TestSessionCheckRetry(unittest.TestCase):
    """The retry wrapper around the grok session probe, with its optional warm hook. A single transient
    false negative must not be trusted; it is retried before it is believed. No real grok call."""

    def _stub(self, results):
        seq = list(results)
        calls = {"n": 0}

        def probe():
            calls["n"] += 1
            item = seq.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        return probe, calls

    def test_first_call_live_returns_immediately(self):
        probe, calls = self._stub([(0, "user (Premium)")])
        self.assertEqual(gr.session_check_with_retry(probe, attempts=3), (0, "user (Premium)"))
        self.assertEqual(calls["n"], 1)

    def test_transient_negative_then_live_is_retried(self):
        # The exact failure mode - a first probe falsely says no session, then the retry sees it live.
        probe, calls = self._stub([(1, ""), (0, "user (Premium)")])
        slept = []
        self.assertEqual(gr.session_check_with_retry(probe, attempts=3, sleep_fn=slept.append),
                         (0, "user (Premium)"))
        self.assertEqual(calls["n"], 2)
        self.assertEqual(len(slept), 1)

    def test_all_negative_returns_last_negative(self):
        probe, calls = self._stub([(1, ""), (1, ""), (1, "")])
        rc, out = gr.session_check_with_retry(probe, attempts=3, sleep_fn=lambda s: None)
        self.assertNotEqual(rc, 0)
        self.assertEqual(calls["n"], 3)

    def test_exception_is_treated_as_transient_and_retried(self):
        probe, calls = self._stub([OSError("probe crashed"), (0, "user (Premium)")])
        self.assertEqual(gr.session_check_with_retry(probe, attempts=3, sleep_fn=lambda s: None),
                         (0, "user (Premium)"))
        self.assertEqual(calls["n"], 2)

    def test_attempts_floor_of_one(self):
        probe, calls = self._stub([(1, "")])
        gr.session_check_with_retry(probe, attempts=0)
        self.assertEqual(calls["n"], 1)

    def test_warm_is_called_once_before_probing(self):
        probe, _ = self._stub([(0, "user (Premium)")])
        warmed = {"n": 0}
        gr.session_check_with_retry(probe, attempts=3, warm=lambda: warmed.__setitem__("n", warmed["n"] + 1))
        self.assertEqual(warmed["n"], 1)

    def test_warm_exception_is_swallowed_and_probe_still_runs(self):
        probe, calls = self._stub([(0, "user (Premium)")])
        def boom():
            raise OSError("warm failed")
        rc, out = gr.session_check_with_retry(probe, attempts=3, warm=boom)
        self.assertEqual((rc, out), (0, "user (Premium)"))
        self.assertEqual(calls["n"], 1)

    def test_warm_then_slow_cold_probe_succeeds_on_retry(self):
        # The live failure mode - a cold probe false-negatives once, then the warmed retry sees the session.
        probe, calls = self._stub([(1, ""), (0, "user (Premium)")])
        warmed = {"n": 0}
        rc, out = gr.session_check_with_retry(probe, attempts=3, sleep_fn=lambda s: None,
                                       warm=lambda: warmed.__setitem__("n", warmed["n"] + 1))
        self.assertEqual((rc, out), (0, "user (Premium)"))
        self.assertEqual(warmed["n"], 1)
        self.assertEqual(calls["n"], 2)

    def test_guard_allows_when_first_probe_is_a_false_negative(self):
        # Integration of the pieces - a flaky first negative wrapped by retry still clears credits_guard.
        probe, _ = self._stub([(1, ""), (0, "user (Premium)")])
        ok, reason = gr.credits_guard({}, lambda: gr.session_check_with_retry(probe, attempts=3,
                                                                       sleep_fn=lambda s: None))
        self.assertTrue(ok)
        self.assertEqual(reason, "")


class TestSessionIsLive(unittest.TestCase):
    """The `grok models` banner check. Live only when the exit is clean and the banner confirms a login."""

    def test_logged_in_banner_is_live(self):
        out = "You are logged in with grok.com.\n\nDefault model: grok-4.7\n"
        self.assertTrue(gr.session_is_live(0, out))

    def test_not_logged_in_is_not_live(self):
        # The false-positive trap - "not logged in" contains "logged in", so a naive substring would pass it.
        self.assertFalse(gr.session_is_live(0, "You are not logged in. Run grok login."))

    def test_nonzero_exit_is_not_live(self):
        self.assertFalse(gr.session_is_live(1, "You are logged in with grok.com."))

    def test_empty_or_unrelated_output_is_not_live(self):
        self.assertFalse(gr.session_is_live(0, ""))
        self.assertFalse(gr.session_is_live(0, "some unrelated banner"))
        self.assertFalse(gr.session_is_live(0, None))


class TestBuildPrompt(unittest.TestCase):
    def test_includes_spec_and_diff_and_format(self):
        p = gr.build_prompt("criterion one: it works", "+added line\n-removed line")
        self.assertIn("criterion one: it works", p)
        self.assertIn("+added line", p)
        self.assertIn("read-only review", p)
        self.assertIn('"verdict"', p)

    def test_empty_spec_gets_placeholder(self):
        p = gr.build_prompt("", "+x")
        self.assertIn("no written spec", p)

    def test_usage_comes_before_the_spec_and_the_diff(self):
        p = gr.build_prompt("the spec text", "+the diff text", "accountants import a bank CSV")
        self.assertLess(p.index("accountants import a bank CSV"), p.index("the spec text"))
        self.assertLess(p.index("the spec text"), p.index("+the diff text"))
        self.assertNotIn("no usage description", p)

    def test_missing_usage_is_stated_and_the_finding_rule_stays(self):
        for usage in ("", "  \n", None):
            p = gr.build_prompt("spec", "+x", usage)
            self.assertIn("no usage description was provided", p)
            self.assertIn("If you cannot name a situation that really happens", p)

    def test_finding_format_asks_for_the_situation(self):
        self.assertIn('"situation"', gr.build_prompt("spec", "+x", "usage"))

    def test_a_broken_project_rule_counts_as_a_finding(self):
        self.assertIn("criterion or project rule", gr.build_prompt("spec", "+x", "usage"))

    def test_prompt_is_directive_against_exploring(self):
        # Keeps the bounded-run fix from silently regressing - the prompt must steer grok off exploration.
        p = gr.build_prompt("spec", "+x")
        self.assertIn("Do NOT explore", p)
        self.assertIn("answer from them", p)

    def test_shell_diff_gets_the_static_review_hint(self):
        # A shell-and-guard diff is the shape that times out, so the prompt must add the read-only-shell hint.
        diff = ("diff --git a/scripts/impl-worktree.sh b/scripts/impl-worktree.sh\n"
                "+++ b/scripts/impl-worktree.sh\n"
                "+case \"/$path/\" in */../*) die traversal ;; esac\n")
        p = gr.build_prompt("spec", diff)
        self.assertIn("includes shell", p)
        self.assertIn("Do NOT try to run the scripts", p)
        self.assertIn("still return your verdict now", p)

    def test_non_shell_diff_has_no_shell_hint(self):
        # The hint must not leak onto a plain Python diff, where the directive prompt already finishes.
        diff = ("diff --git a/app/core.py b/app/core.py\n"
                "+++ b/app/core.py\n"
                "+def handler(x):\n+    return x + 1\n")
        p = gr.build_prompt("spec", diff)
        self.assertNotIn("includes shell", p)


class TestDiffTouchesShell(unittest.TestCase):
    """The pure detector that decides whether the shell hint is added. True on a shell file by extension or
    a shell shebang in an added line, false on an ordinary code diff."""

    def test_sh_file_header_is_shell(self):
        self.assertTrue(gr.diff_touches_shell("diff --git a/x.sh b/x.sh\n+echo hi\n"))

    def test_plusplus_header_sh_is_shell(self):
        self.assertTrue(gr.diff_touches_shell("+++ b/scripts/deploy.bash\n+set -euo pipefail\n"))

    def test_added_bash_shebang_without_sh_extension_is_shell(self):
        # A helper named without .sh still counts when an added line is a bash shebang.
        self.assertTrue(gr.diff_touches_shell("diff --git a/scripts/impl b/scripts/impl\n"
                                              "+#!/usr/bin/env bash\n+set -e\n"))

    def test_bin_sh_shebang_is_shell(self):
        self.assertTrue(gr.diff_touches_shell("+++ b/hook\n+#!/bin/sh\n+exit 0\n"))

    def test_python_diff_is_not_shell(self):
        self.assertFalse(gr.diff_touches_shell("diff --git a/a.py b/a.py\n+import os\n+os.getcwd()\n"))

    def test_python_shebang_is_not_shell(self):
        self.assertFalse(gr.diff_touches_shell("+++ b/tool.py\n+#!/usr/bin/env python3\n+print('x')\n"))

    def test_empty_or_none_diff_is_not_shell(self):
        self.assertFalse(gr.diff_touches_shell(""))
        self.assertFalse(gr.diff_touches_shell(None))

    def test_removed_sh_file_is_still_shell(self):
        # A diff that only deletes shell still concerns shell, so the minus header counts too.
        self.assertTrue(gr.diff_touches_shell("--- a/old.sh\n-echo gone\n"))


class TestParseVerdict(unittest.TestCase):
    def test_clean_json(self):
        reply = '{"verdict": "fail", "summary": "a real bug", "findings": [{"severity": "high"}]}'
        v, s, f = gr.parse_verdict(reply)
        self.assertEqual(v, "fail")
        self.assertEqual(s, "a real bug")
        self.assertEqual(json.loads(f), [{"severity": "high"}])

    def test_json_wrapped_in_prose(self):
        reply = ('Here is my review of the change.\n\n'
                 '{"verdict": "pass", "summary": "looks good", "findings": []}\n')
        v, s, f = gr.parse_verdict(reply)
        self.assertEqual(v, "pass")
        self.assertEqual(s, "looks good")

    def test_braces_before_the_verdict_do_not_hide_it(self):
        final = '{"verdict": "needs-changes", "summary": "s", "findings": [{"issue": "returns {}"}]}'
        for before in ("The API can return `{}` here.\n", "if (x) { y(); }\n", 'It sends {"a": 1}.\n', "{ open\n",
                       '{"verdict": "pass", "summary": "a first thought"}\n', '{"verdict": "pass|fail"}\n'):
            v, s, f = gr.parse_verdict(before + final + "\n")
            self.assertEqual((v, s, json.loads(f)), ("needs-changes", "s", [{"issue": "returns {}"}]), before)

    def test_a_verdict_inside_a_finding_is_not_the_verdict(self):
        v, _, _ = gr.parse_verdict('{"verdict": "fail", "findings": [{"issue": "x", "verdict": "pass"}]}')
        self.assertEqual(v, "fail")

    def test_needs_changes(self):
        v, _, _ = gr.parse_verdict('{"verdict": "needs-changes", "summary": "fix the edge case"}')
        self.assertEqual(v, "needs-changes")

    def test_explicit_inconclusive(self):
        v, _, _ = gr.parse_verdict('{"verdict": "inconclusive", "summary": "declined"}')
        self.assertEqual(v, "inconclusive")

    def test_unknown_verdict_value_becomes_inconclusive(self):
        v, _, f = gr.parse_verdict('{"verdict": "lgtm", "summary": "ship it"}')
        self.assertEqual(v, "inconclusive")
        self.assertIn("lgtm", f)

    def test_no_json_becomes_inconclusive_with_raw_text(self):
        v, s, f = gr.parse_verdict("I cannot review this content.")
        self.assertEqual(v, "inconclusive")
        self.assertIn("cannot review", f)

    def test_empty_reply_becomes_inconclusive(self):
        v, _, _ = gr.parse_verdict("")
        self.assertEqual(v, "inconclusive")
        v, _, _ = gr.parse_verdict(None)
        self.assertEqual(v, "inconclusive")

    def test_verdict_is_never_a_guessed_pass_or_fail(self):
        # The core safety property: anything unparseable is inconclusive, not pass and not fail.
        for junk in ("maybe fine", "pass? fail?", "{broken json", "verdict: pass"):
            v, _, _ = gr.parse_verdict(junk)
            self.assertEqual(v, "inconclusive", junk)


if __name__ == "__main__":
    unittest.main()
