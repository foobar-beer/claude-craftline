#!/usr/bin/env python3
"""Where wf is found: bin/wf as the bare command in Bash. Also the scripts of this plugin that call wf when
PATH does not have it. Run with: python3 tests/test_wfcommand.py"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _HERE)
from fakeneoize import Neoize  # noqa: E402

GROK = """#!/bin/sh
[ "$1" = models ] && { echo "You are logged in with grok.com."; exit 0; }
echo '{"verdict": "pass", "summary": "fine", "findings": []}'
"""


class TestWfCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="wfcommand-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.neoize = Neoize(self.tmp, [("MERGE (n:Review", [{"id": "r"}])])

    def run_in(self, folder, *argv, **extra):
        return subprocess.run(argv, text=True, capture_output=True, env=self.neoize.env(**extra), cwd=folder,
                              timeout=60)

    def test_wf_is_a_bare_command_when_bin_is_on_path(self):
        proc = self.run_in(self.tmp, "sh", "-c", "wf status", PATH=os.path.join(_ROOT, "bin") + ":/usr/bin:/bin")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("work-state for product 'probe'", proc.stdout)

    def test_a_link_to_bin_wf_works(self):
        link = os.path.join(self.tmp, "wf")
        os.symlink(os.path.join(_ROOT, "bin", "wf"), link)
        self.assertEqual(self.run_in(self.tmp, link, "status").returncode, 0)

    def test_grok_review_records_its_verdict_without_wf_on_path(self):
        repo = os.path.join(self.tmp, "repo")
        grok = os.path.join(self.tmp, "grok")
        with open(grok, "w", encoding="utf-8") as fh:
            fh.write(GROK)
        os.chmod(grok, 0o755)
        git = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
        for text in ("one\n", "two\n"):
            with open(os.path.join(repo, "a.txt"), "w", encoding="utf-8") as fh:
                fh.write(text)
            subprocess.run([*git, "add", "-A"], check=True)
            subprocess.run([*git, "commit", "-q", "-m", text], check=True)
        proc = self.run_in(self.tmp, sys.executable, os.path.join(_ROOT, "scripts", "grok-review"), "--task", "t1",
                           "--repo", repo, "--base", "HEAD~1", "--grok", grok)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        [call] = self.neoize.calls()
        self.assertEqual(call["cwd"], repo)
        review = call["request"]["queries"][0]["params"]["props"]
        self.assertEqual((review["reviewer"], review["verdict"], review["taskId"]), ("grok", "pass", "t1"))

    def test_the_graph_is_reached_only_through_lib_graph(self):
        # Another plugin's Python and a connection of its own are what the interface replaced.
        for folder in ("bin", "hooks", "lib", "scripts"):
            for name in os.listdir(os.path.join(_ROOT, folder)):
                path = os.path.join(_ROOT, folder, name)
                if os.path.isfile(path):
                    with open(path, encoding="utf-8") as fh:
                        text = fh.read()
                    for other_way in ("neoizelib", '"docker"', "'docker'"):
                        self.assertNotIn(other_way, text, path)


if __name__ == "__main__":
    unittest.main()
