---
codemode: patch
---

The previous Blood dependency grant for `coding_agent` no longer covers the interactive application. Add `.Env`, `.Scheduler`, `.Stdio` and `.Tty` to the caller’s `caps` and `Dep.caps`, and set `allow_ffi: true` on the dependency. No changes are needed to run `bd`.
