#!/usr/bin/env python3
"""
graph - reaches the knowledge graph through the neoize plugin.

Task records live in the Neo4j that neoize runs. craftline connects to it only through `neoize api`, the
interface neoize offers to other plugins: one JSON request with any number of queries in, one JSON response
out. Each call starts a process, so a caller puts all its queries into one.

neoize takes the product from the working directory and the connection from NEOIZE_NEO4J_*, so the command runs
in the caller's directory with the caller's environment.
"""
import json
import os
import re
import shutil
import subprocess
import time

INTERFACE = 1
SINCE = "0.18.0"  # the first neoize with the interface. plugin.json asks for the same version.

NOT_FOUND = (f"craftline needs the neoize plugin {SINCE} or newer and found none. Install or update neoize "
             "(marketplace foobar-beer/claude-neoize, plugin neoize@foobar-beer), then restart Claude Code.")
TOO_OLD = ("the neoize at {} is older than " + SINCE + ", which craftline needs. Update it with: "
           "claude plugin update neoize@foobar-beer")


class Unavailable(Exception):
    """Nothing was sent: there is no usable neoize or its server does not run. The text says what to do."""


class QueryFailed(Exception):
    """A query failed and the ones after it did not run. answer holds what came before it. may_have_run is
    true when the call may have changed the graph, so it must not be sent again blindly. A call that only
    reads never sets it."""

    def __init__(self, message, answer=None, may_have_run=False):
        super().__init__(message)
        self.answer = answer or {"results": []}
        self.may_have_run = may_have_run


def _published():
    """(command, version) of the neoize that published its place and is still there, or (None, "")."""
    home = os.environ.get("NEOIZE_HOME") or os.path.expanduser("~/.neoize")
    try:
        with open(os.path.join(home, "run", "location.json"), encoding="utf-8") as fh:
            place = json.load(fh)
        if os.path.isfile(place["command"]):
            return place["command"], str(place.get("version"))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None, ""


def find_neoize():
    """The neoize command, or None. Only the Bash tool has it on PATH, so neoize publishes its place."""
    return _published()[0] or shutil.which("neoize")


def wait_for_neoize(limit):
    """Wait until neoize has published its place, at most limit seconds. neoize does it when a session starts,
    at the same time as the hooks of this plugin run. In the first session after an install its place is not
    there yet. After an update it can still name a version that is too old or already removed. In every other
    session this returns at once, also when the graph is off."""
    def order(version):
        return [int(n) for n in re.findall(r"\d+", version)[:3]]
    end = time.monotonic() + limit
    while order(_published()[1]) < order(SINCE) and time.monotonic() < end:
        time.sleep(0.05)


def _environment():
    """The environment for neoize. Claude Code gives the connection options of this plugin to its hooks and
    its MCP server as CLAUDE_PLUGIN_OPTION_*. An option that is not set leaves NEOIZE_NEO4J_* as it is."""
    env = dict(os.environ)
    for name in ("NEO4J_CONTAINER", "NEO4J_USER", "NEO4J_PASSWORD"):
        if env.get("CLAUDE_PLUGIN_OPTION_" + name):
            env["NEOIZE_" + name] = env["CLAUDE_PLUGIN_OPTION_" + name]
    return env


def ask(*queries, server="project", timeout=None):
    """Run the queries in order and return neoize's response: product, products, mode, project and the other
    context fields, with results as one list of rows per query. A query is its text or (text, params). Values
    keep their type. Without queries only the context comes back and the server need not run.

    timeout is in seconds for the whole call. By default every query gets 30, because without HTTP neoize
    starts a cypher-shell for each of them, which takes several seconds on a busy machine."""
    timeout = timeout or 30 * max(1, len(queries))
    command = find_neoize()
    if not command:
        raise Unavailable(NOT_FOUND)
    pairs = [(q, {}) if isinstance(q, str) else q for q in queries]
    request = {"interface": INTERFACE, "server": server, "timeout": timeout,
               "queries": [{"query": text, "params": params} for text, params in pairs]}
    writes = any(re.search(r"\b(CREATE|MERGE|SET|DELETE|REMOVE)\b", text) for text, _ in pairs)
    limit = timeout * 1.25  # neoize keeps the timeout itself. This is for one that hangs.
    try:
        proc = subprocess.run([command, "api"], input=json.dumps(request), capture_output=True,
                              encoding="utf-8", env=_environment(), timeout=limit)
    except subprocess.TimeoutExpired:
        raise QueryFailed(f"neoize did not answer within {limit:.0f}s.", may_have_run=writes) from None
    except OSError as exc:
        raise Unavailable(f"the neoize at {command} does not start: {exc.strerror}") from None
    if proc.returncode == 2 and not proc.stdout:
        raise Unavailable(TOO_OLD.format(command))
    try:
        answer = json.loads(proc.stdout)
    except ValueError:
        said = (proc.stderr.strip().splitlines() or ["nothing on stderr"])[-1]
        raise QueryFailed(f"neoize stopped without an answer: {said}", may_have_run=writes) from None
    answer["results"] = [r["rows"] for r in answer.get("results", [])]
    error = answer.get("error")
    if not error:
        return answer
    if error["code"] in ("not_running", "unsupported_interface"):
        raise Unavailable(error["message"])
    raise QueryFailed(error["message"], answer, writes and error.get("may_have_run", True))


def ask_some(*queries, **options):
    """Like ask, but when a query fails or the time runs out, return what came before it. results is then
    shorter than the queries."""
    try:
        return ask(*queries, **options)
    except QueryFailed as exc:
        return exc.answer
