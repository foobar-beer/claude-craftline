#!/usr/bin/env python3
"""codex-review and external-review with stand-in codex, grok and neoize programs: nothing leaves the machine and no
graph is needed. Run with: python3 tests/test_external_review.py"""
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS = os.path.join(os.path.dirname(_HERE), "scripts")
sys.path[:0] = [_HERE, _SCRIPTS]
from fakeneoize import Neoize  # noqa: E402
import wfgate  # noqa: E402

CHATGPT = "Logged in using ChatGPT"
API_KEY = "API key configured - sk-test***12345"

HANG = """if plan.get("hang"):
    # a child like the one of the npm wrapper and one with a session of its own like a command codex runs
    pids = [os.getpid(), subprocess.Popen(["sleep", "60"]).pid]
    if plan["hang"] == "own session too":
        pids.append(subprocess.Popen(["sleep", "60"], start_new_session=True).pid)
    with open(os.path.join(here, "pids.new"), "w") as fh:
        fh.write(" ".join(map(str, [os.getppid(), *pids])))
    os.rename(os.path.join(here, "pids.new"), os.path.join(here, "pids"))
    time.sleep(60)
"""

CODEX = f"""#!{sys.executable}
import json, os, re, subprocess, sys, time
argv, here = sys.argv[1:], os.path.dirname(os.path.abspath(__file__))
plan = json.load(open(os.path.join(here, "plan.json")))
if argv[:2] == ["login", "status"]:
    # like the real one: the store comes from -c, else from config.toml, else it is the file
    config = os.path.join(os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"), "config.toml")
    setting = argv[argv.index("-c") + 1] if "-c" in argv else open(config).read() if os.path.exists(config) else ""
    store = re.search('^cli_auth_credentials_store *= *"(.*?)"', setting, re.M)
    said = plan["login"].get(store[1] if store else "file", "Not logged in")
    print(said, file=sys.stderr)
    sys.exit(plan.get("login_exit", said == "Not logged in"))
value = lambda flag: argv[argv.index(flag) + 1]
checkout = value("--cd")
time.sleep(plan.get("reads_after", 0))
json.dump({{"argv": argv, "env": sorted(os.environ), "prompt": sys.stdin.read(), "checkout": checkout,
           "code": open(os.path.join(checkout, "a.py")).read(), "schema": json.load(open(value("--output-schema")))}},
          open(os.path.join(here, "codex-call.json"), "w"))
{HANG}time.sleep(plan.get("takes", 0))
for _ in range(plan.get("chatter", 0)):
    for stream in (sys.stdout, sys.stderr):
        print("x" * 300_000, file=stream, flush=True)
    time.sleep(0.6)
for event in plan.get("events", []):
    print(json.dumps(event))
if plan.get("answer") is not None:
    open(value("-o"), "w").write(plan["answer"])
print(plan.get("stderr", ""), file=sys.stderr)
sys.exit(plan.get("exit", 0))
"""

GROK = f"""#!{sys.executable}
import json, os, subprocess, sys, time
here = os.path.dirname(os.path.abspath(__file__))
plan = json.load(open(os.path.join(here, "plan.json")))
if sys.argv[1] == "models":
    sys.exit(print("You are logged in with grok.com."))
open(os.path.join(here, "grok-called"), "w").close()
{HANG}print('{{"verdict": "pass", "summary": "fine", "findings": []}}')
"""

FINDING = {"severity": "high", "location": "a.py:f", "issue": "returns two", "situation": "a user asks for one"}


def answer(verdict, findings=()):
    return json.dumps({"verdict": verdict, "summary": "what I think", "findings": list(findings)})


class ReviewCase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="extreview-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.neoize = Neoize(self.tmp, [("MERGE (n:Review", [{"id": "r"}])])
        self.bin = os.path.join(self.tmp, "programs")
        os.mkdir(self.bin)
        self.program("codex", CODEX)
        self.plan(answer=answer("pass"))
        self.scratch = os.path.join(self.tmp, "tmpdir")
        os.mkdir(self.scratch)
        self.repo = os.path.join(self.tmp, "repo")
        git = ["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        for text in ("def f(): return 1\n", "def f(): return 2\n"):
            with open(os.path.join(self.repo, "a.py"), "w", encoding="utf-8") as fh:
                fh.write(text)
            subprocess.run([*git, "add", "-A"], check=True)
            subprocess.run([*git, "commit", "-q", "-m", "x"], check=True)

    def program(self, name, text):
        path = os.path.join(self.bin, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(path, 0o755)

    def plan(self, login=None, **plan):
        plan["login"] = {"file": CHATGPT} if login is None else login
        with open(os.path.join(self.bin, "plan.json"), "w", encoding="utf-8") as fh:
            json.dump(plan, fh)

    def config(self, text, folder=".codex"):
        os.makedirs(os.path.join(self.tmp, folder), exist_ok=True)
        with open(os.path.join(self.tmp, folder, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def command(self, script, *flags):
        return [sys.executable, os.path.join(_SCRIPTS, script), "--task", "t1", "--repo", self.repo,
                "--base", "HEAD~1", *flags]

    def env(self, **env):
        base = {k: v for k, v in self.neoize.env(PATH=f"{self.bin}:/usr/bin:/bin", TMPDIR=self.scratch).items()
                if k not in ("CRAFTLINE_EXTERNAL_REVIEWER", "XAI_API_KEY", "CODEX_HOME")}
        return {**base, **env}

    def run_script(self, script, *flags, **env):
        return subprocess.run(self.command(script, *flags), text=True, capture_output=True, env=self.env(**env),
                              cwd=self.tmp, timeout=60)

    def assertGone(self, pids):
        """None of the processes runs any more. The system reaps them a moment later, so it waits a little."""
        for _ in range(100):
            rows = subprocess.run(["ps", "-o", "pid=,stat=,args=", "-p", ",".join(map(str, pids))],
                                  capture_output=True, text=True).stdout.splitlines()
            rows = [row for row in rows if not row.split()[1].startswith("Z")]
            if not rows:
                return
            time.sleep(0.1)
        self.fail(f"still running: {rows}")

    def assertNoCheckoutLeft(self):
        trees = subprocess.run(["git", "-C", self.repo, "worktree", "list"], capture_output=True, text=True).stdout
        self.assertEqual(len(trees.splitlines()), 1, trees)
        self.assertEqual(os.listdir(self.scratch), [])

    def called(self, name):
        return os.path.exists(os.path.join(self.bin, name))

    def codex_call(self):
        with open(os.path.join(self.bin, "codex-call.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def recorded(self):
        """(reviewer, verdict, findings) of the last Review that wf wrote."""
        review = self.neoize.calls()[-1]["request"]["queries"][0]["params"]["props"]
        return review["reviewer"], review["verdict"], review["findings"]


class TestCodexReview(ReviewCase):
    def test_the_call_is_read_only_in_a_temporary_checkout_that_is_gone_afterwards(self):
        proc = self.run_script("codex-review", "--model", "some-model")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        call = self.codex_call()
        argv = call["argv"]
        self.assertEqual(argv[0], "exec")
        self.assertEqual(argv[argv.index("--sandbox") + 1], "read-only")
        self.assertEqual(argv[argv.index("--model") + 1], "some-model")
        self.assertEqual(argv[argv.index("--effort") + 1], "high")
        for flag in ("--ephemeral", "--ignore-user-config", "--ignore-rules"):
            self.assertIn(flag, argv)
        self.assertEqual(argv[-1], "-")
        self.assertIn("+def f(): return 2", call["prompt"])
        self.assertIn("Read the files around the diff", call["prompt"])
        self.assertEqual(call["code"], "def f(): return 2\n")
        self.assertNotEqual(call["checkout"], self.repo)
        self.assertNoCheckoutLeft()

    def test_the_effort_is_high_unless_the_flag_says_otherwise(self):
        for flags, effort in (((), "high"), (("--effort", "low"), "low")):
            self.assertEqual(self.run_script("codex-review", *flags).returncode, 0)
            argv = self.codex_call()["argv"]
            self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == "--effort"], [effort])

    def test_what_replaces_the_sign_in_is_not_passed_on(self):
        proc = self.run_script("codex-review", OPENAI_API_KEY="sk-secret", CODEX_API_KEY="sk-secret",
                               CODEX_ACCESS_TOKEN="secret", OPENAI_FEDERATION_RULE_ID="rule", CODEX_HOME="/kept")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        env = self.codex_call()["env"]
        self.assertEqual([n for n in env if n.startswith("OPENAI_")], [])
        self.assertFalse({"CODEX_API_KEY", "CODEX_ACCESS_TOKEN"} & set(env))
        self.assertIn("CODEX_HOME", env)
        self.assertNotIn("secret", proc.stdout + proc.stderr)

    def test_without_a_chatgpt_sign_in_nothing_is_sent_and_nothing_recorded(self):
        broken = "Error loading configuration: bad value sk-test***12345"
        for plan, why in ((dict(login={}), "is not signed in"),
                          (dict(login={"file": API_KEY}), "signed in with an API key"),
                          (dict(login={"file": "Logged in using access token"}), "does not report a ChatGPT sign-in"),
                          # a failure is not a missing sign-in
                          (dict(login={"file": broken}, login_exit=1), "failed with exit 1")):
            self.plan(answer=answer("pass"), **plan)
            proc = self.run_script("codex-review")
            self.assertEqual(proc.returncode, 2, why)
            self.assertIn(why, proc.stderr)
            self.assertEqual("codex login and sign in" in proc.stderr, "failed" not in why)
            self.assertNotIn("sk-test", proc.stdout + proc.stderr)
        self.assertFalse(self.called("codex-call.json"))
        self.assertEqual(self.neoize.calls(), [])

    def test_an_old_sign_in_in_the_store_that_is_not_set_up_is_never_used(self):
        self.config('cli_auth_credentials_store = "keyring"\n')
        self.plan(login={"file": CHATGPT}, answer=answer("pass"))
        signed_out_there = self.run_script("codex-review")
        os.unlink(os.path.join(self.tmp, ".codex", "config.toml"))
        self.plan(login={"keyring": CHATGPT}, answer=answer("pass"))
        signed_out_of_the_file = self.run_script("codex-review")
        for proc in (signed_out_there, signed_out_of_the_file):
            self.assertEqual(proc.returncode, 2, proc.stdout)
            self.assertIn("is not signed in", proc.stderr)
        self.assertFalse(self.called("codex-call.json"))

    def test_the_store_of_the_users_config_is_kept_in_the_review(self):
        # The review ignores config.toml, so without the option codex would look into the file store.
        config = 'model = "m"\n# cli_auth_credentials_store = "file"\ncli_auth_credentials_store = "keyring" # x\n[a]\n'
        self.plan(login={"keyring": CHATGPT, "file": API_KEY}, answer=answer("pass"))
        for folder, env in ((".codex", {}), ("other", {"CODEX_HOME": os.path.join(self.tmp, "other")})):
            self.config(config, folder)
            self.assertEqual(self.run_script("codex-review", **env).returncode, 0)
            argv = self.codex_call()["argv"]
            self.assertEqual(argv[argv.index("-c") + 1], 'cli_auth_credentials_store="keyring"')
            shutil.rmtree(os.path.join(self.tmp, folder))
        self.plan(answer=answer("pass"))
        self.assertEqual(self.run_script("codex-review").returncode, 0)
        self.assertNotIn("-c", self.codex_call()["argv"])

    def test_a_verdict_is_recorded_with_its_findings(self):
        for verdict, findings in (("pass", []), ("fail", [FINDING]), ("needs-changes", [FINDING])):
            with self.subTest(verdict):
                self.plan(answer=answer(verdict, findings))
                proc = self.run_script("codex-review")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                reviewer, recorded, note = self.recorded()
                self.assertEqual((reviewer, recorded), ("codex", verdict))
                for text in (note, proc.stdout):
                    self.assertEqual("a user asks for one" in text, bool(findings))

    def test_a_run_without_a_verdict_is_inconclusive_and_says_why(self):
        limit = [{"type": "turn.started"}, {"type": "turn.failed", "error": {"message": "You hit your usage limit."}}]
        for plan, why in ((dict(events=limit, exit=1, stderr="noise"), "You hit your usage limit."),
                          (dict(exit=101, stderr="thread main panicked"), "exited 101: thread main panicked"),
                          # a failed run does not count, even when it left an answer behind
                          (dict(exit=1, answer=answer("pass")), "exited 1"),
                          (dict(answer="I cannot review this."), "I cannot review this."),
                          (dict(answer=""), "no answer with a verdict"),
                          (dict(), "no answer with a verdict")):
            with self.subTest(why):
                self.plan(**plan)
                self.assertEqual(self.run_script("codex-review").returncode, 0)
                reviewer, verdict, note = self.recorded()
                self.assertEqual((reviewer, verdict), ("codex", "inconclusive"))
                self.assertIn(why, note)

    def test_a_timeout_is_inconclusive_and_stops_what_codex_started(self):
        self.plan(hang="own session too")
        self.assertEqual(self.run_script("codex-review", "--timeout", "2").returncode, 0)
        reviewer, verdict, note = self.recorded()
        self.assertEqual((reviewer, verdict), ("codex", "inconclusive"))
        self.assertIn("timed out after 2s", note)
        with open(os.path.join(self.bin, "pids"), encoding="utf-8") as fh:
            self.assertGone(fh.read().split())
        self.assertNoCheckoutLeft()

    def test_a_long_prompt_arrives_whole_when_codex_reads_it_late(self):
        spec = os.path.join(self.tmp, "spec.md")
        with open(spec, "w", encoding="utf-8") as fh:
            fh.write("a criterion with an \u00e1\n" * 10_000 + "the last criterion\n")
        self.plan(answer=answer("pass"), reads_after=1.2)
        proc = self.run_script("codex-review", "--spec-file", spec, "--timeout", "8")
        self.assertEqual(self.recorded()[:2], ("codex", "pass"), proc.stdout)
        prompt = self.codex_call()["prompt"]
        self.assertGreater(len(prompt), 200_000)
        self.assertIn("the last criterion", prompt)
        self.assertTrue(prompt.endswith("do not defer or ask follow-up questions."), prompt[-80:])

    def test_a_lot_of_output_over_several_waits_does_not_block_and_is_read_to_the_end(self):
        self.plan(chatter=4, events=[{"type": "turn.failed", "error": {"message": "the very last line"}}], exit=1)
        self.run_script("codex-review", "--timeout", "10")
        self.assertIn("the very last line", self.recorded()[2])

    def test_the_gate_takes_every_codex_verdict_as_the_external_review(self):
        task = {"state": "IN_REVIEW", "implementerModel": "opus"}
        criteria, evidence = [{"id": "c", "kind": "test"}], [{"criterionId": "c"}]
        for verdict, blocked in (("pass", False), ("inconclusive", False), ("fail", True), ("needs-changes", True)):
            reviews = [{"verdict": "pass", "reviewer": "sonnet"}, {"verdict": verdict, "reviewer": "codex"}]
            reasons = wfgate.done_blockers(task, criteria, evidence, reviews, bigger_task=True)
            self.assertEqual(bool(reasons), blocked, (verdict, reasons))
            self.assertEqual(wfgate.done_blockers(task, criteria, evidence, reviews, bigger_task=True,
                                                  allow_external_dissent=True), [])


class TestSelection(ReviewCase):
    def setUp(self):
        super().setUp()
        self.program("grok", GROK)

    def test_codex_is_the_default_and_grok_is_a_choice(self):
        grok = {"CRAFTLINE_EXTERNAL_REVIEWER": "grok"}
        for flags, env, used in (([], {}, "codex"), ([], grok, "grok"), (["--reviewer", "grok"], {}, "grok"),
                                 (["--reviewer", "codex"], grok, "codex")):
            with self.subTest(used=used, flags=flags, env=env):
                for name in ("codex-call.json", "grok-called"):
                    if self.called(name):
                        os.unlink(os.path.join(self.bin, name))
                proc = self.run_script("external-review", *flags, **env)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(self.recorded()[:2], (used, "pass"))
                self.assertEqual((self.called("codex-call.json"), self.called("grok-called")),
                                 (used == "codex", used == "grok"))

    def test_a_reviewer_that_cannot_run_is_reported_and_never_replaced(self):
        self.plan(login={})
        signed_out = self.run_script("external-review")
        os.unlink(os.path.join(self.bin, "codex"))
        missing = self.run_script("external-review")
        for proc, why in ((signed_out, "is not signed in"), (missing, "codex CLI was not found")):
            self.assertEqual(proc.returncode, 2)
            self.assertIn(why, proc.stderr)
            self.assertIn("CRAFTLINE_EXTERNAL_REVIEWER=grok", proc.stderr)
            self.assertIn("xAI", proc.stderr)
        self.assertFalse(self.called("grok-called"))
        os.unlink(os.path.join(self.bin, "grok"))
        self.program("codex", CODEX)
        self.plan(answer=answer("pass"))
        proc = self.run_script("external-review", "--reviewer", "grok")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("grok CLI was not found", proc.stderr)
        self.assertIn("CRAFTLINE_EXTERNAL_REVIEWER=codex", proc.stderr)
        self.assertFalse(self.called("codex-call.json"))
        self.assertEqual(self.neoize.calls(), [])

    def test_an_unknown_reviewer_is_refused(self):
        proc = self.run_script("external-review", CRAFTLINE_EXTERNAL_REVIEWER="gemini")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("no reviewer 'gemini'", proc.stderr)
        self.assertFalse(self.called("codex-call.json") or self.called("grok-called"))


class TestStop(ReviewCase):
    """A review that somebody stops, started like Claude Code starts a command: by a shell with a session of its
    own that waits for it. The stop can reach the shell, the review or the whole group."""

    def setUp(self):
        super().setUp()
        self.program("grok", GROK)

    def start(self, reviewer, then="; echo after"):
        """The running shell and the pids of the review, the reviewer and what the reviewer started."""
        command = shlex.join(self.command("external-review", "--reviewer", reviewer))
        shell = subprocess.Popen(["sh", "-c", command + then], env=self.env(), cwd=self.tmp, text=True,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        self.addCleanup(shell.communicate)
        return shell

    def pids(self):
        path = os.path.join(self.bin, "pids")
        for _ in range(200):
            if os.path.exists(path):
                with open(path, encoding="utf-8") as fh:
                    pids = [int(pid) for pid in fh.read().split()]
                os.unlink(path)
                return pids
            time.sleep(0.05)
        self.fail("the reviewer did not start")

    def stop(self, reviewer, target, number):
        shell = self.start(reviewer)
        pids = self.pids()
        if target == "group":
            os.killpg(shell.pid, number)
        else:
            os.kill(shell.pid if target == "shell" else pids[0], number)
        return [shell.pid, *pids]

    def test_nothing_is_left_wherever_the_signal_arrives(self):
        for reviewer in ("codex", "grok"):
            for target, number in (("shell", signal.SIGTERM), ("review", signal.SIGTERM), ("group", signal.SIGTERM),
                                   ("review", signal.SIGHUP), ("group", signal.SIGHUP), ("group", signal.SIGINT)):
                with self.subTest(reviewer=reviewer, target=target, signal=number):
                    self.plan(hang=True if target == "group" else "own session too")
                    self.assertGone(self.stop(reviewer, target, number))
                    self.assertNoCheckoutLeft()
        self.assertEqual(self.neoize.calls(), [], "a stopped review must not satisfy the gate")

    def test_sigkill_to_the_group_ends_the_reviewer_too(self):
        for reviewer in ("codex", "grok"):
            self.plan(hang=True)
            self.assertGone(self.stop(reviewer, "group", signal.SIGKILL))

    def test_a_review_put_in_the_background_outlives_its_shell(self):
        self.plan(answer=answer("pass"), takes=2)
        shell = self.start("codex", then=" & sleep 1")  # the review has begun when the shell ends
        self.assertEqual(shell.wait(timeout=10), 0)
        for _ in range(100):
            if self.neoize.calls():
                break
            time.sleep(0.1)
        self.assertEqual(self.recorded()[:2], ("codex", "pass"))


if __name__ == "__main__":
    unittest.main()
