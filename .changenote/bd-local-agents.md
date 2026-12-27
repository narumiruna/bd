---
codemode: minor
---

Run multiple agents at once in bd. Main can start read-only teammates with `agent_spawn(name, message)`, cancel work without closing the conversation with `agent_cancel`, and close idle tabs with `agent_close`. Use `agent_list` to get the numeric IDs for `agent_send`. In chat, use `/agent add Bob` and `@Bob`. Tab symbols distinguish a local answer (`✓`) from a message delivered to Main (`↙`), a stop (`■`) or a failure (`!`). The header explains the selected tab’s status. Agents can receive work while you read `/help`. Retrieved drafts and recalled messages stay in the addressed tab, even if the text starts with `@all`. Press Esc to stop an agent until you send it another prompt, even across `/new` and `/resume`. Only Main can edit files or run Bash. The team limit of 64 model requests stays in effect until your next prompt, even if you close the last teammate.
