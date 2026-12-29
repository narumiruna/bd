---
codemode: patch
---

In bd, one folder decision now covers project skills and MCP servers, including changed files, subfolders and skills from parent directories. The nearest saved decision wins. Old approvals do not carry over; denials apply to both resources. Replace `bd mcp trust` and `bd mcp untrust` with `/trust`, then restart. Replace `--trust-project-skills` with `--approve --no-mcp` (also disables personal servers). Use `--no-approve` to skip project resources for one run, including resources added before `/reload` in an initially empty folder.
