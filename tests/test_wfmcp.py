#!/usr/bin/env python3
"""Tests for the work-state MCP server, scripts/wf-mcp.

The point: the MCP tool enums must come from the same schema the CLI reads, so there is ONE source for
the evidence and criterion kinds. wf_escalate must pass --criterion through to the same validated path
the CLI uses. Those are pure checks on the tool definitions and the argv a tool builds. The rest runs the
server as Claude Code does and checks the names that agents and commands use, because a mistyped tool name
drops the tool without a word.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader

_SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
sys.path.insert(0, _SCRIPTS)
import wfschema  # noqa: E402
mcp = SourceFileLoader("wf_mcp", os.path.join(_SCRIPTS, "wf-mcp")).load_module()  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fakeneoize import Neoize  # noqa: E402

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _tool(name):
    for t in mcp.TOOLS:
        if t["name"] == name:
            return t
    raise AssertionError(f"no MCP tool '{name}'")


class TestMcpEnumsMatchSchema(unittest.TestCase):
    def test_evidence_kind_enum_is_the_schema_enum(self):
        enum = _tool("wf_evidence")["inputSchema"]["properties"]["kind"]["enum"]
        self.assertEqual(enum, wfschema.enum_for("Evidence", "kind"))
        # And it really carries the new kinds, so an MCP client can record them.
        self.assertIn("review", enum)
        self.assertIn("screenshot", enum)

    def test_criterion_kind_enum_is_the_schema_enum(self):
        enum = _tool("wf_criterion")["inputSchema"]["properties"]["kind"]["enum"]
        self.assertEqual(enum, wfschema.enum_for("AcceptanceCriterion", "kind"))

    def test_no_hardcoded_old_evidence_list_survives(self):
        # The old five-kind list must not be hiding as a literal anywhere in the evidence tool.
        enum = _tool("wf_evidence")["inputSchema"]["properties"]["kind"]["enum"]
        self.assertNotEqual(enum, ["command", "artifact", "diff", "test", "manual"])


class TestMcpEscalateCriterion(unittest.TestCase):
    def test_escalate_input_schema_has_criterion(self):
        props = _tool("wf_escalate")["inputSchema"]["properties"]
        self.assertIn("criterion", props)

    def test_escalate_passes_criterion_through(self):
        captured = {}

        def fake_wf(*sub, timeout=120):
            captured["sub"] = list(sub)
            return True, "ok"

        real = mcp._wf
        mcp._wf = fake_wf
        try:
            ok, _ = mcp.tool_wf_escalate(
                {"reason": "a human call", "task": "t1", "criterion": "c1", "by": "agent"})
        finally:
            mcp._wf = real
        self.assertTrue(ok)
        sub = captured["sub"]
        self.assertIn("--criterion", sub)
        self.assertEqual(sub[sub.index("--criterion") + 1], "c1")
        # It still carries the task the criterion is anchored to, which the CLI requires.
        self.assertIn("--task", sub)

    def test_escalate_without_criterion_sends_no_flag(self):
        captured = {}

        def fake_wf(*sub, timeout=120):
            captured["sub"] = list(sub)
            return True, "ok"

        real = mcp._wf
        mcp._wf = fake_wf
        try:
            mcp.tool_wf_escalate({"reason": "a stream call", "stream": "s1"})
        finally:
            mcp._wf = real
        self.assertNotIn("--criterion", captured["sub"])


class TestServer(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="wfmcp-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def talk(self, env, *requests):
        """Start the server the way .mcp.json says and return its answers."""
        with open(os.path.join(_ROOT, ".mcp.json"), encoding="utf-8") as fh:
            [server] = json.load(fh)["mcpServers"].values()
        options = {k: "picked" if "container" in v else "" for k, v in server["env"].items()}
        argv = [a.replace("${CLAUDE_PLUGIN_ROOT}", _ROOT) for a in server["args"]]
        lines = "".join(json.dumps(dict(r, jsonrpc="2.0", id=i)) + "\n" for i, r in enumerate(requests))
        proc = subprocess.run([server["command"], *argv], input=lines, text=True, capture_output=True,
                              env={**env, **options}, cwd=self.tmp, timeout=60)
        self.assertEqual(proc.stderr, "")
        return [json.loads(line)["result"] for line in proc.stdout.splitlines()]

    def test_a_tool_runs_wf_without_path_and_with_the_plugin_options(self):
        neoize = Neoize(self.tmp, [("RETURN t.state AS state, count(*)", [{"state": "TODO", "n": 4}])])
        hello, listed, called, refused = self.talk(
            neoize.env(NEOIZE_NEO4J_USER="ambient"),
            {"method": "initialize", "params": {"protocolVersion": "2025-06-18"}}, {"method": "tools/list"},
            {"method": "tools/call", "params": {"name": "wf_status", "arguments": {}}},
            {"method": "tools/call", "params": {"name": "wf_start", "arguments": {"task": "nope"}}})
        self.assertEqual(hello["serverInfo"]["name"], "craftline-wf")
        self.assertEqual([t["name"] for t in listed["tools"]], list(mcp.DISPATCH))
        self.assertFalse(called["isError"])
        self.assertIn("  TODO         4", called["content"][0]["text"])
        self.assertTrue(refused["isError"])
        env = neoize.calls()[0]["env"]
        self.assertEqual((env["NEOIZE_NEO4J_CONTAINER"], env["NEOIZE_NEO4J_USER"]), ("picked", "ambient"))


class TestNamesInUse(unittest.TestCase):
    """Claude Code names a plugin's tool mcp__plugin_<plugin>_<server>__<tool>."""

    def test_every_named_tool_exists(self):
        with open(os.path.join(_ROOT, ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
            plugin = json.load(fh)["name"]
        with open(os.path.join(_ROOT, ".mcp.json"), encoding="utf-8") as fh:
            [server] = json.load(fh)["mcpServers"]
        known = {f"mcp__plugin_{plugin}_{server}__{name}" for name in mcp.DISPATCH}
        known |= {"mcp__plugin_neoize_neo4j__read_neo4j_cypher", "mcp__plugin_neoize_neo4j__get_neo4j_schema"}
        used = {}
        for folder in ("agents", "commands", "docs"):
            for path in glob.glob(os.path.join(_ROOT, folder, "*.md")):
                with open(path, encoding="utf-8") as fh:
                    for name in re.findall(r"mcp__\w+", fh.read()):
                        used.setdefault(name, []).append(os.path.basename(path))
        self.assertEqual({n: where for n, where in used.items() if n not in known}, {})
        self.assertIn(f"mcp__plugin_{plugin}_{server}__wf_pack", used)


if __name__ == "__main__":
    unittest.main()
