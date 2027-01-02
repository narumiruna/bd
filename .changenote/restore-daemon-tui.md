---
codemode: patch
---

Restore the original terminal interface for default bd chats, including the framed editor, Markdown replies, command suggestions, model and session pickers, and agent tabs. The model picker uses your saved llama.cpp router after restart or reconnect. Use /session to see the daemon session ID and control status. Use /draft to retrieve unsent text after a history refresh or if another terminal closes an agent tab. Background work and /detach still work.
