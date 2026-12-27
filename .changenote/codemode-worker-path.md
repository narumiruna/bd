---
codemode: minor
---

The example host now runs `./codemode-worker` instead of `./cli`. Build it with `blood build cli.main -o codemode-worker`, rebuild the example host with `blood build host.main`, and update scripts to run `./codemode-worker`.
