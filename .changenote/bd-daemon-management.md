---
codemode: patch
---

bd now starts or reuses one background daemon per home directory for interactive chats. Closing the terminal no longer cancels daemon work. Use /detach to leave, bd -r ID to reconnect, or bd --no-daemon for the original standalone terminal and its pickers. Use bd daemon start, status, stop and restart to manage the service. Restart an older history-only daemon before chatting. Blood callers must provide std.sys.Net and std.sys.Unix and grant .Net to coding_agent for local IPC.
