# v0.1.27

_OpenMinion v0.1.27 Release Brief_

Range: `v0.1.26..v0.1.27` (18 commits)

## Highlights

- Accepted project context in live transcript layout (test/focus).
- Carried missing-plan outcomes without prose matching in brain execution (fix/brain).

## Fixes

- Fixed missing-plan outcome handling during brain execution steps.

## Docs, CI and internal

- Documented session ID resolution and doctor check scope (docs/cortensor).
- Named artifactctl as its own command in the reviewer skill example (docs/examples).
- Updated remote command placement after -- in the opsctl command-plan example (docs/ops).
- Showed the required --name option of the debug module (docs/cli).
- Stated the openminion-eval checkout needed for make lint (docs/contributing).
- Documented SDK runtime ownership and CLI daemon lifecycle (docs/api), including daemon stop rules and data root naming.
- Documented mcp_publish tool selection and pinned its contract (docs/mcp).
- Defined review windows for older pull requests (docs/contributing).

## Check before shipping

- Double-check execution outcomes for brain planning and transcript layout changes to ensure smooth fallback behavior.

> Automated review did not complete for this run; review manually.
