---
codemode: minor
---

The CodeMode worker no longer runs at `./cli` because `cli/` now contains source files. Build it with `blood build cli.main -o codemode-worker`, rebuild the example host with `blood build host.main`, and update scripts to run `./codemode-worker`.
