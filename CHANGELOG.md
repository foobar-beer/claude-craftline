# Changelog

## 0.2.2

- The reviewer learns who uses the product and how before it reads the diff. Every finding names a wrong result in real use or a criterion or project rule that is not met.
- `/init-stream` writes the real usage down with the owner, stores it on each task and puts it in every brief. The lead checks each finding against it before sending it back.
- The implementer builds and tests for that usage.
- `grok-review` takes the usage text with `--usage-file` and asks for the situation behind each finding.

## 0.2.1

- The content commands work with plainvoice 2. `/create-content` and `/audit-content` key the task on `pv gate` and leave the brief, the approval and every waiver to the author.

## 0.2.0

- The external review is honest and finishable. An inconclusive grok run is recorded as an attempt, never as a pass.
- The implementer works in a per-task worktree, with the scratch path safe by construction.
- grok-review documents the shell-diff inconclusive shape and steers the prompt for it.
- Agent prompts are product-neutral.
