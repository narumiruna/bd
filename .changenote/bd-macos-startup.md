---
codemode: patch
---

Fix bd startup on Apple silicon Macs. Settings, sessions, project files, skills and Bash now work without Linux /proc. Blood callers of coding_agent.local_bash must provide std.sys.Fs as well as std.sys.Process.
