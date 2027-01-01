---
description: Optional step before ending a coding session
---

1. Review everything we did in this session
2. If we did any UI changes, update user and dev documentation
3. If we shipped any new feature or notable behaviour change, keep the test surface in sync:
    - add or update the project's manual test scenario(s)
    - add or update its automated coverage (unit, integration or e2e), and any UI screenshots
    - if the project uses neoize and the change touched the structural surface, run
      `/neoize:neoize-refresh` so the graph reflects it (the graph work is the neoize plugin's job, so defer
      to it)
    - if a feature shipped without either, flag the gap to me before wrapping up
4. Check all project repositories for non committed/pushed changes, get back to me if something is pending
5. If PR approvals are needed, we'll take a break so I can merge those
6. If no pending PRs need to be resolved, go ahead with the wrap up:
    - check out the main branch for every repository in the project
    - rebase the main
