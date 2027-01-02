---
codemode: patch
---

Use bd recover ROOT_AGENT_ID to inspect a leftover recovery guard and confirm the reviewed history without replaying work. Recovery and history reads check the initial model against the saved selection, including an inherited model after a child's /new. Recovery no longer holds directory locks while syncing the reviewed files.
