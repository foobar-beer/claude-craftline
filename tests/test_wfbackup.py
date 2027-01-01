#!/usr/bin/env python3
"""wf export, backup and import as processes against a fake neoize. The snapshot is the only copy of the tasks
outside the graph, so a bad run must never replace a good one. Run with: python3 tests/test_wfbackup.py"""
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
from fakeneoize import Neoize  # noqa: E402

TASK = {"id": "t1", "product": "probe", "title": "C:\\dir\\", "highRisk": True}
ESCALATION = {"id": "e1", "product": "probe", "taskId": "t1", "reason": "true", "resolved": False}
SESSION = {"id": "s1", "product": "probe", "compactCount": 3}


class BackupCase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="wfbackup-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.neoize = Neoize(self.tmp)
        self.saved = os.path.join(self.neoize.home, "workstate", "probe.json")

    def wf(self, *argv):
        return subprocess.run([sys.executable, os.path.join(_ROOT, "scripts", "wf"), *argv], text=True,
                              capture_output=True, env=self.neoize.env(), cwd=self.tmp, timeout=60)

    def write(self, text):
        os.makedirs(os.path.dirname(self.saved), exist_ok=True)
        with open(self.saved, "w", encoding="utf-8") as fh:
            fh.write(text)

    def read(self):
        with open(self.saved, encoding="utf-8") as fh:
            return fh.read()


class TestExport(BackupCase):
    def test_values_keep_their_type(self):
        self.neoize.plan([("(n:Task)", [{"props": TASK}]), ("(n:Escalation)", [{"props": ESCALATION}]),
                          ("(n:Session)", [{"props": SESSION}])])
        proc = self.wf("export")
        self.assertEqual((proc.returncode, proc.stderr), (0, ""))
        self.assertEqual(proc.stdout, f"exported 3 work-state node(s) for product 'probe' to {self.saved}\n")
        self.assertEqual(json.loads(self.read())["nodes"],
                         {"Task": [TASK], "Escalation": [ESCALATION], "Session": [SESSION]})
        self.assertEqual(os.listdir(os.path.dirname(self.saved)), ["probe.json"])

    def test_a_failed_query_keeps_the_last_good_file_and_backup_stops_too(self):
        self.write("the last good one")
        self.neoize.plan([("(n:Task)", [{"props": TASK}])], fails_at=len(wfschema.labels()) - 1,
                         error={"code": "query_failed", "message": "boom", "may_have_run": False})
        for command in ("export", "backup"):
            proc = self.wf(command)
            self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (1, "", "wf: graph error: boom\n"))
            self.assertEqual(self.read(), "the last good one")

    def test_an_emptied_graph_keeps_the_last_good_file(self):
        self.write("the last good one")
        proc = self.wf("export")
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))
        self.assertIn("was kept as it is", proc.stderr)
        self.assertEqual(self.read(), "the last good one")


class TestImport(BackupCase):
    def imported(self, nodes):
        """What wf import sends for these records, as label -> records. Also what it prints."""
        self.write(json.dumps({"product": "probe", "nodes": nodes}))
        proc = self.wf("import")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        queries = self.neoize.calls()[-1]["request"]["queries"]
        return {q["query"].split("(n:")[1].split(" ")[0]: q["params"]["records"]
                for q in queries if q["query"].startswith("UNWIND")}, proc.stdout

    def test_an_export_of_an_older_version_gets_its_types_back(self):
        # It holds every value as text. A title that reads "3" is still a text.
        sent, out = self.imported({
            "Task": [{"id": "t1", "product": "probe", "title": "3", "highRisk": "true"}],
            "Escalation": [{"id": "e1", "product": "probe", "reason": "true", "resolved": "false"}],
            "Session": [{"id": "s1", "product": "probe", "compactCount": "3"}]})
        self.assertEqual(sent, {
            "Task": [{"id": "t1", "props": {"title": "3", "highRisk": True}}],
            "Escalation": [{"id": "e1", "props": {"reason": "true", "resolved": False}}],
            "Session": [{"id": "s1", "props": {"compactCount": 3}}]})
        self.assertIn("restored 3 node(s) for product 'probe'", out)

    def test_an_export_of_this_version_comes_back_unchanged(self):
        sent, _ = self.imported({"Task": [TASK], "Escalation": [ESCALATION]})
        self.assertEqual(sent["Task"][0]["props"], {"title": "C:\\dir\\", "highRisk": True})
        self.assertIs(sent["Escalation"][0]["props"]["resolved"], False)

    def test_a_failed_import_says_so(self):
        self.write(json.dumps({"product": "probe", "nodes": {"Task": [TASK]}}))
        self.neoize.plan(fails_at=0, error={"code": "query_failed", "message": "boom", "may_have_run": False})
        proc = self.wf("import")
        self.assertEqual((proc.returncode, proc.stdout), (1, ""))
        self.assertIn("import stopped, so not every record is back: boom. It is safe to run", proc.stderr)

    def test_many_records_go_out_in_parts_a_command_line_can_hold(self):
        many = [{"id": f"e{i}", "product": "probe", "ref": "\u017e" * 1000} for i in range(200)]
        self.write(json.dumps({"product": "probe", "nodes": {"Evidence": many}}))
        self.assertEqual(self.wf("import").returncode, 0)
        parts = [q["params"]["records"] for q in self.neoize.calls()[-1]["request"]["queries"]
                 if q["query"].startswith("UNWIND")]
        self.assertGreater(len(parts), 1)
        self.assertLess(max(len(json.dumps(p)) for p in parts), 128 * 1024)
        self.assertEqual([r["id"] for p in parts for r in p], [e["id"] for e in many])


if __name__ == "__main__":
    unittest.main()
