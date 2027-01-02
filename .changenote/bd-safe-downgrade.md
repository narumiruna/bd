---
codemode: patch
---

Stop the daemon before exporting for legacy bd. The interactive terminal and legacy exporter refuse homes with Agent metadata or recovery guards they cannot enforce. Use a pre-migration backup instead. The terminal and an execution-capable daemon cannot open chats in the same home at the same time. The history service can still run alongside the terminal.
