#!/usr/bin/env python3
"""Wiring test for wf _gather_drift: a failed work-state query must fail closed and loud, never collapse
into an empty row set that reads as 'no drift'. The pure helper is covered in test_wfgate; this guards the
integration in the wf CLI, where the swallow originally lived. No graph is needed: graph.ask is stubbed.
Run with: python3 tests/test_drift_wiring.py"""
import os
import sys
import unittest
from importlib.machinery import SourceFileLoader

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
import fakeneoize  # noqa: E402
_WF = os.path.join(os.path.dirname(_HERE), "scripts", "wf")
wf = SourceFileLoader("wf", _WF).load_module()


class TestGatherDriftFailsClosed(unittest.TestCase):
    def _ask(self, fake):
        self.addCleanup(setattr, wf.graph, "ask", wf.graph.ask)
        wf.graph.ask = fake

    def _failing_at(self, index):
        def ask(*queries, **_):
            got = dict(fakeneoize.answer(queries), results=[[]] * index)
            raise wf.graph.QueryFailed("simulated graph error", got)
        return ask

    def test_all_queries_failing_is_high_and_nonzero(self):
        self._ask(self._failing_at(0))
        findings = wf._gather_drift()
        codes = [f["code"] for f in findings]
        self.assertIn("DRIFT_QUERY_FAILED", codes)
        self.assertEqual(wf.wfgate.drift_exit_code(findings), 2)
        # names the sources that failed, so the operator knows what to check
        msg = next(f["message"] for f in findings if f["code"] == "DRIFT_QUERY_FAILED")
        for src in ("tasks", "escalations", "reviews"):
            self.assertIn(src, msg)

    def test_a_late_failure_names_only_what_is_missing(self):
        self._ask(self._failing_at(2))
        [finding] = wf._gather_drift()
        self.assertEqual(finding["code"], "DRIFT_QUERY_FAILED")
        self.assertIn("(failed: reviews)", finding["message"])

    def test_healthy_queries_do_not_inject_a_failure(self):
        self._ask(lambda *queries, **_: fakeneoize.answer(queries))
        findings = wf._gather_drift()
        self.assertNotIn("DRIFT_QUERY_FAILED", [f["code"] for f in findings])
        self.assertEqual(wf.wfgate.drift_exit_code(findings), 0)


if __name__ == "__main__":
    unittest.main()
