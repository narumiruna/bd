---
codemode: patch
---

In bd Blood Script, use `return await api("firecrawl")` to list a full namespace in one request. Search and inspect declarations, call registered tools with `tools.<name>`, or use `Tools.list_tools` to get all entries and their full descriptions without paging. If a server connects during a script and its catalog changes, bd rejects stale calls instead of redirecting them to another server.
