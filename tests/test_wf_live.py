#!/usr/bin/env python3
"""wf, the hooks and the gate against a real neoize and a real Neo4j. Skipped unless both are named, because
these tests empty the graph:

  docker run -d --name craftline-test -e NEO4J_AUTH=neo4j/craftline-test-pw -p 127.0.0.1:17475:7474 \\
      neo4j:5.26.0-community
  CRAFTLINE_TEST_NEOIZE=/path/to/claude-neoize CRAFTLINE_TEST_CONTAINER=craftline-test \\
      CRAFTLINE_TEST_PASSWORD=craftline-test-pw python3 tests/test_wf_live.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path[:0] = [_HERE, os.path.join(_ROOT, "scripts")]
import wfschema  # noqa: E402
from fakeneoize import bare_env  # noqa: E402

CONTAINER = os.environ.get("CRAFTLINE_TEST_CONTAINER")
NEOIZE = os.environ.get("CRAFTLINE_TEST_NEOIZE")
OLD_EXPORT = os.path.join(_HERE, "data", "export-0.17.1.json")
NASTY = 'Says "no", then: a, b\n  C:\\dir\\ $x `y` {k: 1} [z] NULL TRUE ends in \\'


@unittest.skipUnless(NEOIZE and CONTAINER and CONTAINER != "neoize-neo4j",
                     "needs CRAFTLINE_TEST_NEOIZE and CRAFTLINE_TEST_CONTAINER, a throwaway Neo4j")
class TestRealGraph(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="wflive-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.neoize = os.path.join(os.path.abspath(NEOIZE), "bin", "neoize")
        home = os.path.join(self.tmp, "neoize-home")
        os.makedirs(os.path.join(home, "run"))
        with open(os.path.join(home, "run", "location.json"), "w", encoding="utf-8") as fh:
            json.dump({"interface": 1, "version": "0.18.0", "command": self.neoize}, fh)
        self.env = bare_env(self.tmp, NEOIZE_HOME=home, NEOIZE_NEO4J_CONTAINER=CONTAINER,
                            NEOIZE_NEO4J_PASSWORD=os.environ.get("CRAFTLINE_TEST_PASSWORD") or "neoize-local")
        # A workspace whose one .neoize sits above the folder the session works in.
        self.cwd = os.path.join(self.tmp, "workspace", "repo", "src")
        os.makedirs(self.cwd)
        os.makedirs(os.path.join(self.tmp, "workspace", ".neoize"))
        with open(os.path.join(self.tmp, "workspace", ".neoize", "project.json"), "w", encoding="utf-8") as fh:
            json.dump({"product": "fixture"}, fh)
        self.empty()

    def rows(self, query):
        proc = subprocess.run([self.neoize, "api"], text=True, capture_output=True, env=self.env, cwd=self.cwd,
                              input=json.dumps({"interface": 1, "queries": [{"query": query}]}))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)["results"][0]["rows"]

    def empty(self):
        self.rows("MATCH (n) DETACH DELETE n")

    def records(self):
        return (self.rows("MATCH (n) RETURN labels(n)[0] AS label, properties(n) AS props ORDER BY label, n.id"),
                self.rows("MATCH (a)-[r]->(b) RETURN a.id AS a, type(r) AS r, b.id AS b ORDER BY a, r, b"))

    def run_wf(self, *argv):
        return subprocess.run([os.path.join(_ROOT, "bin", "wf"), *argv], text=True, capture_output=True,
                              env=self.env, cwd=self.cwd)

    def wf(self, *argv):
        proc = self.run_wf(*argv)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout

    def hook(self, name, payload=None):
        return subprocess.run([sys.executable, os.path.join(_ROOT, "hooks", name)], text=True, capture_output=True,
                              input=json.dumps(payload or {}), env=self.env, cwd=self.cwd)

    def test_migrate_names_the_constraints_the_way_neoize_expects(self):
        self.wf("migrate")
        names = {r["name"] for r in self.rows("SHOW CONSTRAINTS YIELD name RETURN name")}
        self.assertLessEqual({f"wf_{label.lower()}_key" for label in wfschema.labels()}, names)
        self.assertIn(f"migrate: {len(wfschema.labels())} work-state constraints", self.wf("migrate"))

    def test_the_gate_from_start_to_done(self):
        self.wf("stream", "s", "--title", NASTY)
        self.wf("task", "t", "--stream", "s", "--title", NASTY)
        self.wf("criterion", "--task", "t", "--id", "c", "--kind", "test", "--text", NASTY)
        self.wf("start", "t", "--model", "opus")
        self.assertEqual(self.hook("stop-completion-nudge.py").returncode, 2)
        empty = os.path.join(self.tmp, "empty.diff")
        open(empty, "w").close()
        refused = self.run_wf("done", "t", "--diff-file", empty)
        self.assertEqual(refused.returncode, 1)
        for reason in ("it must be IN_REVIEW", "'c'", "no current Review"):
            self.assertIn(reason, refused.stderr)
        self.wf("evidence", "--task", "t", "--criterion", "c", "--kind", "command", "--ref", NASTY)
        self.assertIn(f"evidence (command): {NASTY}\n", self.wf("pack", "t"))
        self.wf("submit", "t")
        self.assertEqual(self.hook("stop-completion-nudge.py").returncode, 0)
        self.wf("review", "--task", "t", "--reviewer", "sonnet", "--verdict", "pass")
        self.assertIn("task 't' DONE. 1 criteria satisfied", self.wf("done", "t", "--diff-file", empty))
        self.assertIn("illegal transition DONE", self.run_wf("start", "t").stderr)
        self.assertIn("stream 's': READY", self.wf("release-readiness", "--stream", "s"))

    def test_a_task_with_nothing_optional_shows_no_placeholder(self):
        seen = [self.wf("stream", "s", "--title", "S"), self.wf("task", "t", "--stream", "s", "--title", "T"),
                self.wf("criterion", "--task", "t", "--id", "c", "--kind", "manual", "--text", "x"),
                self.wf("start", "t"), self.wf("evidence", "--task", "t", "--kind", "manual", "--ref", "x"),
                self.wf("evidence", "--task", "t", "--criterion", "c", "--kind", "manual", "--ref", "x"),
                self.wf("review", "--task", "t", "--reviewer", "m", "--verdict", "fail"),
                self.wf("escalate", "--reason", "x", "--task", "t"), self.wf("escalate", "--reason", "x"),
                self.wf("escalate", "--reason", "x", "--stream", "s")]
        for command in (["pack", "t"], ["open"], ["open", "--stream", "s"], ["status"], ["drift"],
                        ["drift", "--json"], ["release-readiness", "--stream", "s"], ["submit", "t"], ["done", "t"]):
            proc = self.run_wf(*command)
            seen.append(proc.stdout + proc.stderr)
        seen += [self.hook(name).stdout + self.hook(name).stderr
                 for name in ("session-context.py", "precompact-checkpoint.py", "stop-completion-nudge.py")]
        self.assertIn("TASK t  [IN_PROGRESS]  T\n  stream: s\n", seen[10])
        for text in seen:
            self.assertNotRegex(text, r"NULL|None|null")

    def test_work_from_neoize_0_17_1_carries_on(self):
        self.wf("import", "--file", OLD_EXPORT)
        status = self.wf("status")
        self.assertIn("  open escalations: 1\n  awaiting owner: 1 task parked", status)
        pack = self.wf("pack", "t1")
        self.assertIn("[WAIT] c2", pack)
        self.assertIn('evidence (command): run "x", exit 0\nsecond line\n', pack)
        context = json.loads(self.hook("session-context.py").stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("IN_PROGRESS  t1 [X-1]  Says \"hi\", then more", context)
        self.assertIn("open escalations needing a decision: 1", context)
        self.hook("precompact-checkpoint.py", {"session_id": "sess", "trigger": "manual"})
        self.assertEqual(self.rows("MATCH (s:Session) RETURN s.compactCount AS n"), [{"n": 2}])
        self.assertIn("IN_PROGRESS -> IN_REVIEW", self.wf("submit", "t1"))

    def test_export_and_import_lose_nothing(self):
        self.wf("import", "--file", OLD_EXPORT)
        self.wf("evidence", "--task", "t2", "--kind", "manual", "--ref", NASTY)
        before = self.records()
        types = {(r["label"], k): type(v) for r in before[0] for k, v in r["props"].items()
                 if not isinstance(v, str)}
        self.assertEqual(types, {("Escalation", "resolved"): bool, ("Session", "compactCount"): int,
                                 ("Task", "highRisk"): bool})
        path = os.path.join(self.tmp, "x.json")
        self.wf("export", "--out", path)
        self.empty()
        self.assertIn(f"restored {len(before[0])} node(s)", self.wf("import", "--file", path))
        self.assertEqual(self.records(), before)


if __name__ == "__main__":
    unittest.main()
