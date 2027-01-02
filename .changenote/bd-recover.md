---
codemode: patch
---

Use bd recover ROOT_AGENT_ID to inspect a leftover recovery guard and confirm the reviewed history without replaying work. Recovery and history reads check the initial model against the saved selection. New managed journals include the Session ID so the daemon can detect exchanged files, even for forks of the same Agent. Recovery no longer holds directory locks while syncing the reviewed files.
