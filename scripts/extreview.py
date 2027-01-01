"""extreview - what codex-review and grok-review have in common: the prompt, the throwaway checkout, reading the
verdict and recording it. Each of the two scripts adds only how its own CLI is checked and called.

The verdict is data. main() returns 0 once the review is recorded, whatever the verdict. It returns 2 when the
reviewer cannot run here and nothing was sent. It returns 1 when something else went wrong.

Inconclusive, never a guess. A refusal, a timeout, a crash or a reply without a known verdict is recorded as
'inconclusive', never as a pass and never as a fail. It is a recorded attempt. It satisfies the gate's "an
external review exists" requirement and nothing more, so the change still rests on the cross-model pass alone.

Privacy is the operator's informed call. A review sends the diff, the spec and the usage text to the vendor. For
a private repo a one-line reminder is printed. It does not block.
"""
import abc
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

WF = os.path.join(os.path.dirname(os.path.realpath(__file__)), "wf")  # the wf CLI of this plugin

VALID_VERDICTS = ("pass", "fail", "needs-changes", "inconclusive")
DISSENT = ("fail", "needs-changes")
_SHELL_EXTS = (".sh", ".bash", ".zsh", ".ksh")
_SHELL_SHEBANG_TOKENS = ("bash", "/sh", " sh", "zsh", "dash", "ksh", "/env sh")


def diff_touches_shell(diff):
    """Whether the unified diff adds or changes shell. Pure. True when a changed file is a shell script by
    extension, or an added line is a shell shebang. Shell-and-guard diffs are the shape most prone to time
    out to inconclusive: their quoting, globbing and path-guard logic tempts a reviewer to trace or run the
    script step by step rather than read it, which a read-only bounded run cannot do, so the prompt gets a
    focused static-review hint when this is true."""
    for raw in (diff or "").splitlines():
        line = raw.strip()
        if line.startswith(("diff --git ", "+++ ", "--- ")) and line.endswith(_SHELL_EXTS):
            return True
        if raw.startswith("+") and not raw.startswith("+++"):
            body = raw[1:].strip().lower()
            if body.startswith("#!") and any(tok in body for tok in _SHELL_SHEBANG_TOKENS):
                return True
    return False


def usage_section(usage):
    """The part of the prompt that says who uses the product and what therefore counts as a finding. Pure.
    A reviewer that does not know the real usage invents one, so with no usage text the prompt says that it
    is missing and still holds every finding to a real situation."""
    usage = (usage or "").strip() or (
        "(no usage description was provided; work out from the spec and the diff who uses this and how. Do "
        "not assume a user or an environment they give no sign of)")
    return (
        "=== WHO USES THIS AND HOW ===\n"
        f"{usage}\n\n"
        "Read that first, because it decides what counts. A finding is either a wrong result in real use or "
        "a stated criterion or project rule the change does not meet. For a wrong result, name who the user is, what they do "
        "and what goes wrong for them. If you cannot name a situation that really happens in this usage, do "
        "not report it. Do not invent inputs, users or environments to make the change break. Do not ask for "
        "limits, guards or tests for cases outside this usage. Hostile input counts only where the usage "
        "includes attackers or untrusted input, as on a public server. A restriction that blocks something "
        "these users ordinarily do is a defect.\n\n")


_FROM_THE_DIFF = (
    "Everything you need is in this prompt. The spec and the full unified diff are included, so "
    "answer from them directly. Do NOT explore or index the repository. Do NOT read files unless a "
    "specific line of the diff cannot be judged without one precise file; if so, open at most one or two "
    "named files and no more. Spend your effort on the verdict, not on browsing. ")
_WITH_THE_CHECKOUT = (
    "The spec and the full unified diff are in this prompt. Your working directory is a checkout of the "
    "code with the change applied. Read the files around the diff wherever you need them to judge it, for "
    "example the rest of a changed function, its callers and its tests. ")
_SHELL_HINT = (
    "This change includes shell. Review the shell by reading it. Reason statically about quoting, "
    "word splitting, globbing, set -euo pipefail, exit status and the path-guard logic straight "
    "from the diff. Do NOT try to run the scripts or trace them by executing commands. This is a "
    "read-only review so you cannot run them. Attempting to run or step through them will burn your "
    "turns and your time without producing a verdict, which is the common way a shell review ends "
    "with no answer. Where a shell behavior cannot be fully settled by reading, note that in one "
    "line of the summary and still return your verdict now.\n\n")


def build_prompt(spec, diff, usage="", diff_only=True):
    """The review instruction. Pure. It states the read-only intent, hands over the usage, the spec and the
    diff and fixes the form of the verdict.

    diff_only is for a reviewer with a small cap on its turns and no enforced reply format (Grok). Left to
    explore a full checkout such a run wanders and hits the cap before it answers, so it is told to answer
    from the prompt and to end its reply with the JSON object. When the diff touches shell it also gets a hint
    to judge the shell by reading it. That is a best-effort mitigation, not a proven fix. Without diff_only
    the reviewer is told to read around the diff and that its whole reply is the JSON object."""
    spec = (spec or "").strip() or "(no written spec was provided; judge the change on its own merits)"
    how_to_read = _FROM_THE_DIFF if diff_only else _WITH_THE_CHECKOUT
    hurry = " Decide quickly and reply." if diff_only else ""
    shell_hint = _SHELL_HINT if diff_only and diff_touches_shell(diff) else ""
    reply = ("Reply with your findings first, then end with a single JSON object on its own line with nothing "
             "after it, of the form:\n" if diff_only else
             "Your whole reply is one JSON object of the form:\n")
    return (
        "You are an independent code reviewer from outside the team. Review the change below and return a "
        f"verdict. {how_to_read}This is a read-only "
        "review. Do not modify, create or delete any file. Do not run commands that change state.\n\n"
        "Judge whether the change is correct for the people who use it and whether it meets its spec. Look for "
        "real defects: logic errors, ordinary cases it misses, a criterion the spec states but the code does "
        f"not meet and a test that does not prove the criterion it is for.{hurry}\n\n"
        f"{usage_section(usage)}"
        f"{shell_hint}"
        "=== SPEC AND ACCEPTANCE CRITERIA ===\n"
        f"{spec}\n\n"
        "=== UNIFIED DIFF UNDER REVIEW ===\n"
        f"{diff}\n\n"
        "=== HOW TO REPLY ===\n"
        f"{reply}"
        '{\"verdict\": \"pass|fail|needs-changes\", \"summary\": \"one or two sentences\", '
        '\"findings\": [{\"severity\": \"high|medium|low\", \"location\": \"file:symbol\", '
        '\"issue\": \"what is wrong and why\", '
        '\"situation\": \"who does what and what they get, or the criterion or rule that is not met\"}]}\n'
        "Use \"pass\" only if you would sign off as is. Use \"needs-changes\" for fixable issues and "
        "\"fail\" for a change that should not land. Report every finding you are confident of. Return the "
        "JSON object in this run; do not defer or ask follow-up questions."
    )


def _json_block(text):
    """The slice from the first '{' to the last '}', or '' if there is no plausible object. Lets us pull a
    JSON object out of a reply that wraps it in prose."""
    i = (text or "").find("{")
    j = (text or "").rfind("}")
    return text[i:j + 1] if i != -1 and j > i else ""


def parse_verdict(text):
    """(verdict, summary, findings) from the reply. A reply we cannot parse into a known verdict is
    'inconclusive', never a guessed pass or fail. Pure. findings is a JSON string or the raw reply."""
    text = text or ""
    for chunk in (text.strip(), _json_block(text)):
        if not chunk:
            continue
        try:
            obj = json.loads(chunk)
        except Exception:
            continue
        if isinstance(obj, dict) and "verdict" in obj:
            v = str(obj.get("verdict", "")).strip().lower()
            summary = str(obj.get("summary", "")).strip()
            findings = json.dumps(obj.get("findings", [])) if obj.get("findings") is not None else ""
            if v in VALID_VERDICTS:
                return v, summary, findings
            return "inconclusive", summary, chunk
    return "inconclusive", "", text.strip()[:2000]


def run(cmd, cwd=None, timeout=None):
    return subprocess.run(cmd, cwd=cwd, timeout=timeout, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


class Reviewer(abc.ABC):
    """One outside reviewer. The script of each vendor fills this in and passes it to main()."""
    name = ""              # the CLI, the reviewer name on the Review and the start of the script's own name
    vendor = ""            # the company the diff goes to
    training_setting = ""  # where its account keeps the training setting
    default_timeout = 600

    def add_arguments(self, ap):
        """The flags only this reviewer has."""

    def limits(self, args):
        """Its own settings for the dry run, for example 'max-turns=6 '."""
        return ""

    @abc.abstractmethod
    def check(self, program):
        """(ok, reason). Whether a review would run on the owner's subscription."""

    def build_prompt(self, spec, diff, usage):
        return build_prompt(spec, diff, usage)

    @abc.abstractmethod
    def ask(self, program, prompt, checkout, args):
        """(verdict, summary, findings) of one review with `checkout` as the working directory."""

    def about_inconclusive(self, diff):
        """What to add when the review of this diff ended without a verdict, or ''."""
        return ""


def _arguments(reviewer, argv):
    title = reviewer.name.capitalize()
    ap = argparse.ArgumentParser(
        prog=f"{reviewer.name}-review",
        description=f"Run {title} as an external second opinion on a task's change and record the verdict. The "
                    f"diff, the spec and the usage text go to {reviewer.vendor}.")
    ap.add_argument("--task", required=True, help="the work-state task id the review is OF")
    ap.add_argument("--repo", default=".", help="path to the git repo under review (default: cwd)")
    ap.add_argument("--base", required=True, help="base ref of the change (diff is base..head)")
    ap.add_argument("--head", default="HEAD", help="head ref of the change (default: HEAD)")
    ap.add_argument("--spec-file", help="file with the spec and acceptance criteria to judge against")
    ap.add_argument("--usage-file",
                    help="file saying who uses the product, for what and how; findings are held to it")
    ap.add_argument("--private", action="store_true",
                    help="the repo is private: print the one-time training-off reminder (does not block)")
    reviewer.add_arguments(ap)
    ap.add_argument("--timeout", type=int, default=reviewer.default_timeout,
                    help=f"seconds before the {title} run is abandoned (default {reviewer.default_timeout})")
    ap.add_argument(f"--{reviewer.name}", dest="program", default=None,
                    help=f"path to the {reviewer.name} CLI (default: found on PATH)")
    ap.add_argument("--wf", default=None, help="path to the wf CLI (default: the one of this plugin)")
    ap.add_argument("--dry-run", action="store_true",
                    help=f"build the diff and prompt and print the plan, without calling {title} or wf")
    return ap.parse_args(argv)


def _read(path):
    if not path:
        return ""
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def main(reviewer, argv=None):
    args = _arguments(reviewer, argv)
    me = f"{reviewer.name}-review"

    def say(text):
        print(f"{me}: {text}", file=sys.stderr)

    repo = os.path.abspath(args.repo)
    program = args.program or shutil.which(reviewer.name)
    wf = args.wf or WF

    # The billing check comes first, so a review never runs on metered credits by accident.
    if not args.dry_run:
        if not program:
            say(f"refusing to run. The {reviewer.name} CLI was not found on PATH (--{reviewer.name} to point at "
                f"it).")
            return 2
        ok, reason = reviewer.check(program)
        if not ok:
            say(f"refusing to run. {reason}")
            return 2

    diff_proc = run(["git", "-C", repo, "diff", f"{args.base}..{args.head}"])
    if diff_proc.returncode != 0:
        say(f"could not compute the diff {args.base}..{args.head}: {diff_proc.stderr.strip()}")
        return 1
    diff = diff_proc.stdout
    if not diff.strip():
        say(f"the diff {args.base}..{args.head} is empty; nothing to review.")
        return 1

    spec, usage = _read(args.spec_file), _read(args.usage_file)
    if not usage.strip():
        say("NOTE no usage description (--usage-file), so the reviewer has to infer who uses this. Check its "
            "findings against the real usage before acting on them.")
    prompt = reviewer.build_prompt(spec, diff, usage)

    if args.private:
        say(f"NOTE this repo is private, so the diff and spec go to {reviewer.vendor}. One-time setting: turn off "
            f"training on your data in {reviewer.training_setting}. This is a reminder, not a block.")

    if args.dry_run:
        print(f"[dry-run] repo={repo} task={args.task} diff={args.base}..{args.head} "
              f"({len(diff.splitlines())} diff lines)")
        print(f"[dry-run] {reviewer.name}={program} wf={wf} {reviewer.limits(args)}timeout={args.timeout}")
        print("[dry-run] prompt follows:\n")
        print(prompt)
        return 0

    # A throwaway worktree at the head commit. The reviewer reads the real code there and the live working tree
    # is never touched.
    checkout = tempfile.mkdtemp(prefix=f"{me}-wt-")
    added = False
    try:
        add = run(["git", "-C", repo, "worktree", "add", "--detach", checkout, args.head])
        if add.returncode != 0:
            say(f"could not create the review worktree: {add.stderr.strip()}")
            return 1
        added = True
        verdict, summary, findings = reviewer.ask(program, prompt, checkout, args)
    finally:
        if added:
            run(["git", "-C", repo, "worktree", "remove", "--force", checkout])
        shutil.rmtree(checkout, ignore_errors=True)

    # Record the Review through wf, in the repo so the product resolves correctly. A dissent is surfaced here
    # but acted on only by the DONE gate.
    note = summary or "(no summary)"
    if findings:
        note = f"{note} | findings: {findings}"
    note = f"[{'private' if args.private else 'public'} diff {args.base}..{args.head}] {note}"
    rec = run([wf, "review", "--task", args.task, "--reviewer", reviewer.name,
               "--verdict", verdict, "--findings", note[:4000]], cwd=repo)
    if rec.returncode != 0:
        say(f"the verdict is '{verdict}' but wf review failed, so it is not recorded: {rec.stderr.strip()}")
        return 1

    print(f"{me}: task '{args.task}' external review recorded: {verdict}.")
    if summary:
        print(f"  {summary}")
    if verdict == "inconclusive":
        print("  inconclusive means a recorded attempt, not a verdict. The outside reviewer did not return "
              "a usable judgement this time. It satisfies the gate's requirement that an external review "
              "exists, nothing more. It is not a pass, not a dissent and not a guaranteed second opinion, "
              "so do not read the external gate as a certain verdict. Re-run for a real opinion.")
        more = reviewer.about_inconclusive(diff)
        if more:
            print(f"  {more}")
    if verdict in DISSENT:
        print("  this is a dissent: the DONE gate will refuse until it is addressed or waived with "
              "wf done --allow-external-dissent --reason.")
    return 0
