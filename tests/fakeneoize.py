"""A stand-in for the neoize plugin, so the tests need no container.

answer() is what `neoize api` would answer, for tests that replace graph.ask in this process. install() puts a
command on disk that answers the same way, for tests that run wf, a hook or the MCP server as a process. Rows
come from routes: the first [text, rows] whose text is in the query gives its rows. Without a match a query
returns no rows."""
import json
import os
import sys

CONTEXT = {"interface": 1, "version": "0.18.0", "product": "probe", "products": ["shared", "probe"],
           "mode": "global", "project": {}, "home": "/nowhere", "neoize_dir": "/nowhere/.neoize",
           "project_dir": "/nowhere", "server": "project", "container": "neoize-neo4j", "running": True}

COMMAND = """#!{python}
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
plan = json.load(open(os.path.join(here, "plan.json")))
if sys.argv[1:] != ["api"]:
    sys.exit("only api is faked")
text = sys.stdin.read()
request = json.loads(text)
with open(os.path.join(here, "calls.jsonl"), "a") as fh:
    fh.write(json.dumps({{"request": request, "cwd": os.getcwd(),
                         "env": {{k: v for k, v in os.environ.items() if k.startswith(("NEOIZE_", "CLAUDE_"))}}}}) + "\\n")
time.sleep(plan.get("sleep", 0))
if "raw" in plan:
    sys.stdout.write(plan["raw"]); sys.stderr.write(plan.get("stderr", "")); sys.exit(plan.get("exit", 0))
answer = dict(plan["context"], server=request.get("server", "project"), results=[])
for i, q in enumerate(request.get("queries", [])):
    if i == plan.get("fails_at"):
        answer["error"] = dict(plan["error"], query=i)
        break
    answer["results"].append({{"rows": next((rows for part, rows in plan["routes"] if part in q["query"]), [])}})
if plan.get("error") and "fails_at" not in plan:
    answer["error"] = plan["error"]
print(json.dumps(answer))
sys.exit(1 if "error" in answer else 0)
"""


def route(routes, text):
    return next((rows for part, rows in routes if part in text), [])


def answer(queries, routes=(), **context):
    texts = [q if isinstance(q, str) else q[0] for q in queries]
    return {**CONTEXT, **context, "results": [route(routes, t) for t in texts]}


class Neoize:
    """A fake neoize command with its own NEOIZE_HOME. env() has neither wf nor neoize on PATH."""

    def __init__(self, tmp, routes=(), **plan):
        self.tmp = os.path.realpath(tmp)
        self.home = os.path.join(self.tmp, "neoize-home")
        self.command = os.path.join(self.tmp, "plugin", "bin", "neoize")
        os.makedirs(os.path.dirname(self.command), exist_ok=True)
        os.makedirs(os.path.join(self.home, "run"), exist_ok=True)
        with open(self.command, "w", encoding="utf-8") as fh:
            fh.write(COMMAND.format(python=sys.executable))
        os.chmod(self.command, 0o755)
        with open(os.path.join(self.home, "run", "location.json"), "w", encoding="utf-8") as fh:
            json.dump({"interface": 1, "version": "0.18.0", "command": self.command}, fh)
        self.plan(routes, **plan)

    def plan(self, routes=(), **plan):
        plan = {"context": dict(CONTEXT, home=self.home), "routes": list(routes), **plan}
        with open(os.path.join(os.path.dirname(self.command), "plan.json"), "w", encoding="utf-8") as fh:
            json.dump(plan, fh)

    def calls(self):
        path = os.path.join(os.path.dirname(self.command), "calls.jsonl")
        if not os.path.isfile(path):
            return []
        with open(path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh]

    def env(self, **extra):
        return bare_env(self.tmp, NEOIZE_HOME=self.home, **extra)


def bare_env(tmp, **extra):
    """An environment like the one of a hook: no wf and no neoize on PATH, nothing of this machine's setup."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("NEOIZE_", "CLAUDE_"))}
    return {**env, "HOME": tmp, "PATH": "/usr/bin:/bin", **extra}
