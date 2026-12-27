---
codemode: minor
---

Run multiple agents at once in bd. Main can start read-only teammates with `agent_spawn(name, message)`, cancel work with `agent_cancel` and close idle tabs with `agent_close`. `agent_list` and `agent_spawn` return agent IDs. Use numeric ID arrays instead of names for `agent_send`, and `message` instead of `task` for `agent_spawn`. In chat, use `/agent add Bob` and `@Bob` as before. Only Main can edit files or run Bash.
