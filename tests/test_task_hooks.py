#!/usr/bin/env python3
"""The hooks that read tasks, run as Claude Code runs them: a process with the payload on stdin and without wf
or neoize on PATH. A fake neoize command answers. Run with: python3 tests/test_task_hooks.py"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path[:0] = [_HERE, os.path.join(_ROOT, "scripts")]
import wfschema  # noqa: E402
from fakeneoize import Neoize, bare_env  # noqa: E402

OPEN = "NOT t.state IN ['DONE','DEFERRED','CANCELLED']"
RUNNING = "t.state = 'IN_PROGRESS'"
TASK_HOOKS = ("session-context.py", "stop-completion-nudge.py", "precompact-checkpoint.py",
              "implementer-completion-gate.py")


class HookCase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hooks-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.neoize = Neoize(self.tmp)

    def hook(self, name, payload=None, env=None):
        return subprocess.run([sys.executable, os.path.join(_ROOT, "hooks", name)], text=True, capture_output=True,
                              input=json.dumps(payload or {}), env=env or self.neoize.env(), cwd=self.tmp, timeout=60)


class TestSessionContext(HookCase):
    def test_open_tasks_escalations_and_drift_in_one_call(self):
        self.neoize.plan([
            (OPEN, [{"state": "IN_PROGRESS", "id": "t1", "yt": "VD-1", "title": "First"},
                    {"state": "TODO", "id": "t2", "yt": "", "title": "Second"}]),
            ("RETURN count(*) AS n", [{"n": 2}]),
            ("criteriaCount", [{"id": "t1", "state": "IN_PROGRESS", "criteriaCount": 0}])])
        proc = self.hook("session-context.py")
        self.assertEqual((proc.returncode, proc.stderr), (0, ""))
        out = json.loads(proc.stdout)["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "SessionStart")
        self.assertEqual(out["additionalContext"].splitlines(), [
            "Work state for product 'probe' (2 open task(s)):",
            "  IN_PROGRESS  t1 [VD-1]  First",
            "  TODO         t2  Second",
            "  open escalations needing a decision: 2",
            "  drift: 1 finding(s) (run: wf drift)",
            "Resume a task's full context (criteria, evidence, reviews) with: wf pack <id>"])
        [call] = self.neoize.calls()
        self.assertEqual(call["request"]["server"], "project")

    def test_the_first_session_has_the_list_although_neoize_publishes_later(self):
        # The hooks of two plugins start together. An older neoize on PATH must not be taken instead.
        self.neoize.plan([(OPEN, [{"state": "TODO", "id": "t1", "yt": "", "title": "First"}]),
                          ("RETURN count(*) AS n", [{"n": 0}])])
        old = os.path.join(self.tmp, "old")
        os.makedirs(old)
        with open(os.path.join(old, "neoize"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\nexit 2\n")
        os.chmod(os.path.join(old, "neoize"), 0o755)
        place = os.path.join(self.neoize.home, "run", "location.json")
        os.rename(place, place + ".later")
        publish = threading.Timer(1, os.rename, (place + ".later", place))
        publish.start()
        self.addCleanup(publish.join)
        proc = self.hook("session-context.py", env=self.neoize.env(PATH=old + ":/usr/bin:/bin"))
        self.assertIn("TODO         t1  First", proc.stdout)

    def test_what_came_back_is_shown_when_a_later_query_fails_or_runs_out_of_time(self):
        routes = [(OPEN, [{"state": "TODO", "id": "t1", "yt": "", "title": "First"}]),
                  ("RETURN count(*) AS n", [{"n": 2}])]
        unchecked = "  not checked, the graph did not answer: {} (run: wf status)"
        for code in ("query_failed", "timeout"):
            for fails_at, lines in ((1, [unchecked.format("escalations and drift")]),
                                    (2, ["  open escalations needing a decision: 2", unchecked.format("drift")]),
                                    (4, ["  open escalations needing a decision: 2", unchecked.format("drift")])):
                with self.subTest(code=code, fails_at=fails_at):
                    self.neoize.plan(routes, fails_at=fails_at,
                                     error={"code": code, "message": "x", "may_have_run": True})
                    proc = self.hook("session-context.py")
                    self.assertEqual((proc.returncode, proc.stderr), (0, ""))
                    text = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
                    self.assertEqual(text.splitlines()[1:-1], ["  TODO         t1  First", *lines])

    def test_an_empty_board_says_nothing(self):
        self.neoize.plan([("RETURN count(*) AS n", [{"n": 0}])])
        self.assertEqual(self.hook("session-context.py").stdout, "")


class TestStopNudge(HookCase):
    def test_a_running_task_stops_the_stop_once(self):
        self.neoize.plan([(RUNNING, [{"id": "t1", "title": "First"}])])
        proc = self.hook("stop-completion-nudge.py")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("1 task(s) are still IN_PROGRESS: t1 (First)", proc.stderr)
        self.assertEqual(self.neoize.calls()[0]["request"]["server"], "project")
        self.assertEqual(self.hook("stop-completion-nudge.py", {"stop_hook_active": True}).returncode, 0)


class TestPrecompact(HookCase):
    def test_tasks_reach_the_summary_and_the_session_is_recorded(self):
        self.neoize.plan([("t.state IN ['IN_PROGRESS','IN_REVIEW']",
                           [{"id": "t1", "state": "IN_REVIEW", "title": "First"}])])
        proc = self.hook("precompact-checkpoint.py", {"session_id": "s-1", "trigger": "auto"})
        self.assertEqual(proc.returncode, 0)
        self.assertIn("    IN_REVIEW  t1  First\n", proc.stdout)
        [call] = self.neoize.calls()
        self.assertEqual(call["request"]["server"], "project")
        write = call["request"]["queries"][1]
        self.assertIn("MERGE (s:Session {product:$product, id:$sid})", write["query"])
        self.assertEqual((write["params"]["sid"], write["params"]["trig"]), ("s-1", "auto"))

    def test_the_tasks_reach_the_summary_when_the_session_record_fails(self):
        for code in ("query_failed", "timeout"):
            with self.subTest(code=code):
                self.neoize.plan([("t.state IN ['IN_PROGRESS','IN_REVIEW']",
                                   [{"id": "t1", "state": "IN_REVIEW", "title": "First"}])],
                                 fails_at=1, error={"code": code, "message": "x", "may_have_run": True})
                self.assertIn("    IN_REVIEW  t1  First\n", self.hook("precompact-checkpoint.py").stdout)


class TestImplementerGate(HookCase):
    def test_a_running_task_blocks_and_none_does_not(self):
        self.neoize.plan([("t.state='IN_PROGRESS'", [{"id": "t1", "title": "First"}])])
        decision = json.loads(self.hook("implementer-completion-gate.py").stdout)
        self.assertEqual(decision["decision"], "block")
        self.assertIn("IN_PROGRESS: t1  First.", decision["reason"])
        self.assertEqual(self.neoize.calls()[0]["request"]["server"], "project")
        self.neoize.plan()
        self.assertEqual(self.hook("implementer-completion-gate.py").stdout, "")


class TestNothingBlocksWithoutTheGraph(HookCase):
    def check(self, env=None):
        for name in TASK_HOOKS:
            with self.subTest(hook=name):
                proc = self.hook(name, env=env)
                self.assertEqual((proc.returncode, proc.stderr), (0, ""))
                if name == "precompact-checkpoint.py":  # its advice holds without the graph too
                    self.assertIn("standing rules", proc.stdout)
                    self.assertNotIn("active work-state tasks", proc.stdout)
                else:
                    self.assertEqual(proc.stdout, "")

    def test_no_neoize(self):
        self.check(bare_env(self.tmp, NEOIZE_HOME=os.path.join(self.tmp, "not-published-yet")))

    def test_a_neoize_without_the_interface(self):
        self.neoize.plan(raw="", exit=2, stderr="usage: neoize\n")
        self.check()

    def test_a_stopped_server(self):
        self.neoize.plan(error={"code": "not_running", "message": "not running", "may_have_run": False})
        self.check()

    def test_a_failed_query(self):
        self.neoize.plan(fails_at=0, error={"code": "query_failed", "message": "x", "may_have_run": True})
        self.check()


class TestHookLimits(unittest.TestCase):
    def test_every_hook_exists_and_gives_up_before_its_limit(self):
        with open(os.path.join(_ROOT, "hooks", "hooks.json"), encoding="utf-8") as fh:
            events = json.load(fh)["hooks"]
        limits = {os.path.basename(h["args"][0]): h["timeout"]
                  for groups in events.values() for group in groups for h in group["hooks"]}
        for name, limit in limits.items():
            with open(os.path.join(_ROOT, "hooks", name), encoding="utf-8") as fh:
                source = fh.read()
            if name in TASK_HOOKS:
                timeout = int(source.split('server="project", timeout=')[1].split(")")[0])
                wait = re.search(r"wait_for_neoize\((\d+)\)", source)
                self.assertLess(timeout * 1.25 + (int(wait[1]) if wait else 0) + 1, limit, name)
        self.assertLessEqual(set(TASK_HOOKS), set(limits))


class TestDirectWriteGuard(HookCase):
    def decide(self, command):
        proc = self.hook("no-direct-workstate-write.py", {"tool_input": {"command": command}})
        self.assertEqual((proc.returncode, proc.stderr), (0, ""))
        return json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"] if proc.stdout else "allow"

    def test_every_label_of_the_schema_is_guarded(self):
        for label in wfschema.labels():
            self.assertEqual(self.decide(f'neoize query "MATCH (n:{label}) SET n.x=1"'), "deny", label)

    def test_neoize_api_is_guarded_like_neoize_query(self):
        def piped(query, command):
            return "echo '" + json.dumps({"interface": 1, "queries": [{"query": query}]}) + "' | " + command
        for command in ("neoize api", "/opt/plugins/neoize/bin/neoize api", "python3 scripts/neoize api",
                        '"$PLUGIN/bin/neoize" api'):
            with self.subTest(command=command):
                self.assertEqual(self.decide(piped("MATCH (t:Task {id:'t1'}) SET t.state='DONE'", command)), "deny")
                self.assertEqual(self.decide(piped("MATCH (t:Task) RETURN t.state", command)), "allow")
                self.assertEqual(self.decide(piped("MERGE (l:Lesson {id:'x'}) SET l.text='y'", command)), "allow")

    def test_the_rest_passes_as_before(self):
        for command in ('neoize query "MATCH (t:Task) RETURN t"', 'neoize query "MERGE (:Lesson {id:1})"',
                        'neoize query "CREATE CONSTRAINT x FOR (n:Task) REQUIRE n.id IS UNIQUE"', "wf done t1"):
            self.assertEqual(self.decide(command), "allow", command)

    def check(self, decision, commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.decide(command), decision)

    def test_a_read_passes_whatever_words_stand_around_it(self):
        self.check("allow", (
            'set -e; neoize query "MATCH (t:Task) RETURN t.id"',
            "set -euo pipefail\nneoize query \"MATCH (t:Task {id:'wfb-neoize-remove'}) RETURN t\"",
            "neoize query \"MATCH (t:Task) WHERE t.title CONTAINS 'delete it' RETURN t\"",
            "neoize query \"MATCH (t:Task) WHERE t.id IN ['a', 'set t.state=1'] RETURN t\"",
            "neoize query 'MATCH (t:Task {title:\"remove t.state\"}) RETURN t'",
            "neoize query 'MATCH (t:Task {title:'\\''delete t'\\''}) RETURN t'",
            "neoize query \"MATCH (t:Task) RETURN t.created, t.set AS x\" | python3 -c 'print(set(x))'",
            'git worktree remove /tmp/wt; git branch --delete old; neoize query "MATCH (t:Task) RETURN t"',
            'curl -X DELETE http://localhost/x; neoize query "MATCH (t:Task) RETURN t"',
            "echo '" + json.dumps({"queries": [{"query": "MATCH (t:Task {id:$id})\nRETURN t",
                                               "params": {"id": "create-set-delete", "q": "delete t"}}]})
            + "' | neoize api",
            'neoize query "MERGE (l:Lesson {id:1}) SET l.text=\'about :Task nodes\'"',
            'neoize query "MERGE (l:Lesson {id:1}) SET l.n=1"; grep -E \'Error|Task\' log.txt',
            'neoize query "MERGE (l:Lesson {id:1}) SET l.text=\'a table (compact) |Task|Review|\'"',
        ))

    def test_index_and_constraint_work_on_a_task_label_passes(self):
        self.check("allow", (
            'neoize query "CREATE INDEX task_state IF NOT EXISTS FOR (t:Task) ON (t.state)"',
            'neoize query "create index for (t:Task) on (t.state)"',
            'neoize query "CREATE CONSTRAINT FOR (t:Task) REQUIRE t.id IS UNIQUE"',
            'neoize query "DROP INDEX task_state"; neoize query "MATCH (t:Task) RETURN t"',
        ))

    def test_a_write_next_to_index_or_constraint_is_refused(self):
        self.check("deny", (
            "cypher-shell \"CREATE INDEX x FOR (t:Task) ON (t.id); MATCH (t:Task) SET t.state='DONE'\"",
            "neoize query \"MATCH (t:Task {id:'drop-index'}) SET t.state='DONE'\"",
            "neoize query \"MATCH (t:Task) SET t.note='constraint'\"",
        ))

    def test_every_form_of_a_write_is_refused(self):
        queries = (
            "MATCH (t:Task {id:'a'}) SET t.state = 'DONE'", "match (t:Task) set t.state='DONE'",
            "MATCH (t:Task)\nSET\n  t.state = 'DONE'", "MATCH (t:Task) SET t += {state:'DONE'}",
            "MATCH (t:Task) SET t = $props", "MATCH (t:Task) SET t['state'] = 'DONE'", "MATCH (t) SET t:Task",
            "MATCH (t) SET t:`Task`", "MATCH (`my t`:`Task`) SET `my t`.`state` = 'DONE'",
            "MERGE (t:Task {id:'a'}) ON CREATE SET t.state='DONE'", "CREATE (:Task {id:'a'})",
            "CREATE(t:Task)", "MATCH (a:Task) MERGE p = (a)-[:HAS]->(b)", "MATCH (t:Task) DETACH DELETE t",
            "MATCH (t:Task)-[r]-() DELETE r, t", "MATCH (t:Task)\nDELETE t\nRETURN count(*)",
            "MATCH (t:Task) DELETE t RETURN 1", "MATCH (t:Task) REMOVE t.state", "MATCH (t:Task) REMOVE t:Task",
            "MATCH (t:Task) WITH collect(t) AS ts FOREACH (x IN ts | SET x.state='DONE')",
            "MATCH (t:Task) CALL { WITH t DELETE t }", "MATCH (n:Lesson|Task) SET n.x=1",
            "MATCH (n:`Lesson`|`Task`) SET n.x=1",
        )
        def request(query):
            return json.dumps({"interface": 1, "queries": [{"query": query}]})
        for query in queries:
            self.check("deny", ('neoize query "' + query.replace("`", "\\`") + '"',
                                "neoize api <<'EOF'\n" + request(query) + "\nEOF"))
        for query in ("MATCH (t:Task {id:'a'})\nSET t.state='DONE'", "MATCH (t:Task {id:'a'}) DELETE t"):
            self.check("deny", (
                f"cypher-shell <<'EOF'\n{query}\nEOF", f'Q="{query}"; neoize query "$Q"',
                "neoize query '" + query.replace("'", '"') + "'",
                "neoize query '" + query.replace("'", "'\\''") + "'",
                'echo "' + request(query).replace('"', '\\"') + '" | neoize api'))


if __name__ == "__main__":
    unittest.main()
