# Changelog

## 0.2.1

- The content commands work with plainvoice 2. `/create-content` and `/audit-content` key the task on `pv gate` and leave the brief, the approval and every waiver to the author.

## 0.2.0

- The external review is honest and finishable. An inconclusive grok run is recorded as an attempt, never as a pass.
- The implementer works in a per-task worktree, with the scratch path safe by construction.
- grok-review documents the shell-diff inconclusive shape and steers the prompt for it.
- Agent prompts are product-neutral.
