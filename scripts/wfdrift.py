#!/usr/bin/env python3
"""
wfdrift - what `wf drift`, `wf status` and the session start hook ask the graph to find drift. The rules
themselves are in wfgate.drift_findings, which needs no graph.
"""
import os

import wfgate
import wfschema

# An escalation waits on the owner until resolved is true. A graph restored by an older `wf import` holds
# the text "false" where wf writes false, so the values are compared as text.
OPEN_ESCALATION = "coalesce(toLower(toString(e.resolved)),'false') <> 'true'"

SOURCES = ("tasks", "escalations", "reviews")
QUERIES = (
    "MATCH (t:Task) WHERE t.product IN $products "
    "OPTIONAL MATCH (t)-[:HAS_CRITERION]->(c:AcceptanceCriterion) "
    "RETURN t.id AS id, t.state AS state, count(c) AS criteriaCount",
    "MATCH (e:Escalation) WHERE e.product IN $products "
    "RETURN e.id AS id, coalesce(e.taskId,'') AS taskId, "
    "coalesce(toString(e.resolved),'false') AS resolved, "
    "coalesce(e.resolvedBy,'') AS resolvedBy, coalesce(e.at,'') AS at",
    "MATCH (r:Review)-[:OF]->(t:Task) WHERE r.product IN $products "
    "RETURN t.id AS taskId, r.verdict AS verdict, r.reviewer AS reviewer, coalesce(r.at,'') AS at",
)


def approver(project):
    """Who may approve a deferral: the human owner of this machine or project, never an agent. Configurable
    so the plugin is not tied to one person: NEOIZE_APPROVER wins, else project.json "approver", else the
    schema's generic default. Set NEOIZE_APPROVER to your own handle to personalise it."""
    return os.environ.get("NEOIZE_APPROVER") or project.get("approver") or wfschema.DEFERRAL_APPROVER


def findings(results, project):
    """The drift findings over the rows of QUERIES. Results are shorter than QUERIES when a query failed. A
    source with no answer is never read as 'no drift': it becomes a high-severity DRIFT_QUERY_FAILED, so the
    gate fails closed and loud. The ages are computed here so wfgate stays pure."""
    failed = SOURCES[len(results):]
    tasks, escalations, reviews = [*results, *([] for _ in failed)]
    escalations = [dict(e, ageHours=wfgate.age_hours(e["at"])) for e in escalations]
    found = wfgate.drift_findings(tasks, escalations, reviews, approver=approver(project))
    unanswered = wfgate.query_failure_finding(failed)
    return ([unanswered] if unanswered else []) + found


def summary(found):
    """The one line that says how much drift there is, or an empty string without any."""
    if not found:
        return ""
    highs = sum(1 for f in found if f.get("severity") == "high")
    return f"drift: {len(found)} finding(s){f', {highs} high' if highs else ''} (run: wf drift)"
