---
codemode: minor
---

Local builds now use `bin/`. Build bd with `blood build bd.main -o bin/bd` and run `./bin/bd`. For CodeMode, run `blood build cli.main -o bin/codemode-worker` and `blood build host.main -o bin/host`. Update scripts to use `./bin/codemode-worker` and `./bin/host` instead of `./cli` and `./host`. For WASI, use `bin/codemode-worker.wasm` as the output path.
