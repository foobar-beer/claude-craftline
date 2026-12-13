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
