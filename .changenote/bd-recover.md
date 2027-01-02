---
codemode: patch
---

Use bd recover ROOT_AGENT_ID to inspect a leftover recovery guard and confirm the reviewed history without replaying work. Recovery and history reads reject a journal if its initial model conflicts with the explicit selection saved for that Session.
