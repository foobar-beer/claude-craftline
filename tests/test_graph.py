#!/usr/bin/env python3
"""Tests for lib/graph, the one way craftline reaches neoize. They also cover what a user reads when neoize is missing
or too old. A fake neoize command stands in for the plugin. Run with: python3 tests/test_graph.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path[:0] = [_HERE, os.path.join(_ROOT, "lib")]
import graph  # noqa: E402
from fakeneoize import Neoize, bare_env  # noqa: E402

FAILURE = {"code": "query_failed", "message": "boom", "may_have_run": False}


class GraphCase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="graph-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.neoize = Neoize(self.tmp)
        self.use(self.neoize.env())

    def use(self, env):
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)


class TestAsk(GraphCase):
    def test_many_queries_go_out_in_one_call_and_values_keep_their_type(self):
        rows = [{"n": 3, "yes": True, "none": None, "text": "ends in \\", "list": [1, "a"]}]
        self.neoize.plan([("RETURN 1", rows)])
        answer = graph.ask("RETURN 1", ("RETURN $x", {"x": "ž\n\"\\"}), server="global", timeout=7)
        self.assertEqual(answer["results"], [rows, []])
        self.assertEqual(answer["product"], "probe")
        [call] = self.neoize.calls()
        self.assertEqual(call["request"], {
            "interface": 1, "server": "global", "timeout": 7,
            "queries": [{"query": "RETURN 1", "params": {}}, {"query": "RETURN $x", "params": {"x": "ž\n\"\\"}}]})

    def test_every_query_adds_to_the_default_limit(self):
        graph.ask("A", "B", "C")
        graph.ask()
        self.assertEqual([c["request"]["timeout"] for c in self.neoize.calls()], [90, 30])

    def test_neoize_runs_in_the_callers_folder_with_the_callers_environment(self):
        # The product is resolved from there, for example in a worktree or a child repo of a workspace.
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.tmp)
        self.use({"NEOIZE_PRODUCT": "other", "CLAUDE_PROJECT_DIR": "/some/project", **self.neoize.env()})
        graph.ask()
        [call] = self.neoize.calls()
        self.assertEqual(call["cwd"], self.tmp)
        self.assertEqual(call["env"]["NEOIZE_PRODUCT"], "other")
        self.assertEqual(call["env"]["CLAUDE_PROJECT_DIR"], "/some/project")

    def test_plugin_options_reach_neoize_and_an_empty_one_changes_nothing(self):
        self.use(self.neoize.env(CLAUDE_PLUGIN_OPTION_NEO4J_CONTAINER="mine", CLAUDE_PLUGIN_OPTION_NEO4J_USER="",
                                 CLAUDE_PLUGIN_OPTION_NEO4J_PASSWORD="pw", NEOIZE_NEO4J_CONTAINER="ambient",
                                 NEOIZE_NEO4J_USER="ambient"))
        graph.ask()
        env = self.neoize.calls()[0]["env"]
        self.assertEqual([env["NEOIZE_NEO4J_" + k] for k in ("CONTAINER", "USER", "PASSWORD")],
                         ["mine", "ambient", "pw"])

    def test_a_failed_query_keeps_the_answers_before_it(self):
        self.neoize.plan([("A", [{"a": 1}])], fails_at=1, error=FAILURE)
        with self.assertRaises(graph.QueryFailed) as caught:
            graph.ask("A", "B", "C")
        self.assertEqual(str(caught.exception), "boom")
        self.assertEqual(caught.exception.answer["results"], [[{"a": 1}]])
        self.assertFalse(caught.exception.may_have_run)

    def test_a_crash_or_a_hang_counts_as_may_have_run_for_a_write(self):
        for plan, text in (({"raw": "", "exit": 1, "stderr": "Traceback\nValueError: x\n"}, "ValueError: x"),
                           ({"sleep": 5}, "did not answer")):
            with self.subTest(plan=plan):
                self.neoize.plan(**plan)
                for queries, writes in ((["MATCH (n) RETURN n.created"], False),
                                        (["MATCH (n) RETURN n", "MATCH (n) SET n.x=1"], True)):
                    with self.assertRaises(graph.QueryFailed) as caught:
                        graph.ask(*queries, timeout=0.8)
                    self.assertIn(text, str(caught.exception))
                    self.assertEqual(caught.exception.may_have_run, writes)


class TestFindNeoize(GraphCase):
    def test_the_published_place_wins_and_path_is_the_fallback(self):
        on_path = os.path.join(self.tmp, "on-path")
        os.makedirs(on_path)
        shutil.copy(self.neoize.command, on_path)
        self.use(self.neoize.env(PATH=on_path + ":/usr/bin:/bin"))
        self.assertEqual(graph.find_neoize(), self.neoize.command)
        os.remove(self.neoize.command)  # an update removed the folder it points to
        self.assertEqual(graph.find_neoize(), os.path.join(on_path, "neoize"))

    def test_none_without_either(self):
        for content in (None, "", "[]", '{"command": null}'):
            with self.subTest(content=content):
                place = os.path.join(self.neoize.home, "run", "location.json")
                if content is None:
                    os.remove(place)
                else:
                    with open(place, "w", encoding="utf-8") as fh:
                        fh.write(content)
                self.assertIsNone(graph.find_neoize())


class TestWaitForNeoize(GraphCase):
    def setUp(self):
        super().setUp()
        self.place = os.path.join(self.neoize.home, "run", "location.json")
        with open(self.place, encoding="utf-8") as fh:
            self.good = json.load(fh)

    def publish(self, **place):
        with open(self.place, "w", encoding="utf-8") as fh:
            json.dump({**self.good, **place}, fh)

    def waits(self, limit=5):
        """How often it looked again before it went on. neoize publishes during the third pause."""
        pauses = []

        def sleep(_):
            pauses.append(1)
            if len(pauses) == 3:
                self.publish()
        with mock.patch.object(graph.time, "sleep", sleep):
            graph.wait_for_neoize(limit)
        return len(pauses)

    def test_no_pause_when_the_place_is_known(self):
        # Also when the graph is off, because nothing is asked here.
        self.assertEqual(self.waits(), 0)
        self.publish(version="0.19.0")
        self.assertEqual(self.waits(), 0)
        self.assertEqual(self.neoize.calls(), [])

    def test_it_goes_on_once_neoize_has_published(self):
        os.remove(self.place)
        self.assertEqual(self.waits(), 3)
        self.assertEqual(graph.find_neoize(), self.neoize.command)

    def test_a_removed_or_too_old_neoize_is_not_taken(self):
        for old in ({"command": os.path.join(self.tmp, "removed", "neoize")}, {"version": "0.17.9"}):
            with self.subTest(old=old):
                self.publish(**old)
                self.assertEqual(self.waits(), 3)

    def test_it_gives_up_at_the_limit(self):
        os.remove(self.place)
        begun = time.monotonic()
        graph.wait_for_neoize(0.2)
        self.assertLess(time.monotonic() - begun, 2)


class TestWhatTheUserReads(GraphCase):
    def wf(self, *argv, env=None):
        return subprocess.run([os.path.join(_ROOT, "bin", "wf"), *argv], text=True, capture_output=True,
                              env=env or self.neoize.env(), cwd=self.tmp, timeout=60)

    def assertOneSentence(self, proc, *parts):
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "")
        self.assertEqual(proc.stderr.count("\n"), 1, proc.stderr)
        for part in parts:
            self.assertIn(part, proc.stderr)

    def test_every_graph_command_says_what_to_install(self):
        env = bare_env(self.tmp, NEOIZE_HOME=os.path.join(self.tmp, "nothing-here"))
        for argv in (["status"], ["pack", "t"], ["open"], ["drift"], ["migrate"], ["export"], ["import"],
                     ["start", "t", "--model", "opus"], ["evidence", "--task", "t", "--kind", "test", "--ref", "r"]):
            with self.subTest(argv=argv):
                self.assertOneSentence(self.wf(*argv, env=env), "needs the neoize plugin " + graph.SINCE,
                                       "foobar-beer/claude-neoize", "neoize@foobar-beer")

    def test_a_neoize_without_the_interface_is_named_as_too_old(self):
        self.neoize.plan(raw="", exit=2, stderr="usage: neoize ...\n")
        self.assertOneSentence(self.wf("status"), "older than " + graph.SINCE, "claude plugin update")

    def test_a_stopped_server_says_how_to_start_it(self):
        why = "Neo4j container 'neoize-neo4j' is not running. Start it with: neoize up"
        self.neoize.plan(error={"code": "not_running", "message": why, "may_have_run": False})
        proc = self.wf("status")
        self.assertEqual((proc.returncode, proc.stderr), (1, f"wf: {why}\n"))

    def test_help_needs_no_neoize(self):
        proc = self.wf("help", env=bare_env(self.tmp, NEOIZE_HOME="/nowhere"))
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_a_write_with_a_lost_answer_says_to_look_first(self):
        for message in ("connection lost.", "connection lost"):
            with self.subTest(message=message):
                self.neoize.plan(fails_at=0, error=dict(FAILURE, message=message, may_have_run=True))
                before = len(self.neoize.calls())
                proc = self.wf("stream", "s", "--title", "x")
                self.assertEqual(proc.returncode, 1)
                self.assertIn("connection lost. A change may have been made", proc.stderr)
                self.assertEqual(len(self.neoize.calls()), before + 1)  # and it was not sent again

    def test_a_reading_command_with_a_lost_answer_does_not_speak_of_a_change(self):
        for plan in ({"fails_at": 0, "error": dict(FAILURE, message="connection lost", may_have_run=True)},
                     {"raw": "", "exit": 1, "stderr": "connection lost\n"}):
            self.neoize.plan(**plan)
            for argv in (["status"], ["pack", "t"], ["open"], ["release-readiness", "--stream", "s"], ["export"]):
                with self.subTest(plan=plan, argv=argv):
                    proc = self.wf(*argv)
                    self.assertIn("connection lost\n", proc.stderr)
                    self.assertNotIn("change", proc.stderr)


class TestManifest(unittest.TestCase):
    def test_the_dependency_names_the_version_wf_asks_for(self):
        with open(os.path.join(_ROOT, ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
            [dependency] = json.load(fh)["dependencies"]
        self.assertEqual(dependency, {"name": "neoize", "marketplace": "foobar-beer", "version": ">=" + graph.SINCE})
        with open(os.path.join(_ROOT, ".claude-plugin", "marketplace.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["allowCrossMarketplaceDependenciesOn"], ["foobar-beer"])


if __name__ == "__main__":
    unittest.main()
