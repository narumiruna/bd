# Bundle the Blood subset interpreter with bd

**Status: Accepted for implementation.** This revises the compile-every-program decision in [ADR 0001](0001-language-agnostic-codemode-with-blood-and-wasi.md) for the default dialect. Keep its isolation and host authorization requirements. Release depends on both packaged smoke tests, including Apple silicon.

## Context and problem statement

Compiling each program gives Main full Blood semantics but requires a separately administered Linux toolchain, compiler sandbox and runtime. We need the first installed `bd` to run dependent tool calls offline on both release platforms. The standalone JSON Lines worker is neither a sandbox nor a guest binding. Its stdout must not become a tool channel.

## Considered options

1. Keep compilation as the only runtime. That excludes ordinary installs and macOS.
2. Package the interpreter with a separate Wasm runner. This would require locating, updating and verifying two executables together.
3. Link the interpreter and engine into `bd`. The Linux prototype linked successfully, so we do not need a helper.

## Decision outcome

Build [the guest](../../cmd/blood-script/) once for `wasm32-wasip1`, with SIMD disabled. Link it and the [pinned Wasmi engine](../../pkg/codemode/host/engine/Cargo.toml) into the native binary. Wasmi 2.0.6 is available under MIT or Apache-2.0. Ship the dependency notices. Build on each native runner with the [pinned Blood toolchain](../../workspace.blood), Clang, wasm-ld and Rust with Cargo. Users need none of these to run CodeMode.

Use `language: "blood-script"` for Main by default. Await one tool at a time, use object arguments, handle rejections with `catch` and return a string. This is not full Blood or JavaScript. Keep the installed Linux compiler available only through `bd --codemode blood` with `language: "blood"`. Never try the other runtime on error. Keep the standalone worker and direct tools independent.

Validate the embedded module lazily. Share only the engine and module. Each call has new memory, interpreter state, fuel and permissions. The only imports are `env.bd_source_v1`, `env.bd_call_v1`, `env.bd_result_v1` and `wasi_snapshot_preview1.proc_exit`. No stdio, files, environment, sockets or general WASI implementation. A request suspends the guest. The engine checks both buffers before handing the request to the existing host dispatcher. Only the dispatcher may act on the project, run host Bash or use the MCP registry. Resume only the same suspended instance with the matching reply. Never export snapshots or replay a call.

Limit linear memory to 64 MiB, fuel to 250 slices of 2 million units, and elapsed time including tools to 120 seconds. Check cancellation between slices and around dispatch. Dropping a suspended run discards it, not the effects of completed calls. Keep the interpreter's 4 KiB source, 1 KiB strings (including results), 16 KiB suspension and structured data, 64 KiB managed work and 10,000 steps. Cap calls at 32. Reject an invalid request, trap or exceeded budget rather than switching to native execution.

## Consequences and confirmation

- The executable grows, but an atomic replacement also upgrades or rolls back the entire runtime. No asset lookup, downloads or cleanup of old Linux installations.
- The prototype guest was 764,288 bytes. A cold Linux x86-64 release-mode engine test, including module validation, a suspended read and a final string, took 14 ms and peaked at 7,152 KiB RSS for the test process. These are observations, not service guarantees.
- Engine fixtures refuse stdout and ambient imports, invalid ranges and runaway guests. [Host fixtures](../../pkg/codemode/host/script_tests.blood) check dependent reads, edits, both Bash schemas, registered tools, errors, cancellation and fresh runs. Require the [packaged checks](../development.md#verify-bd-codemode) on Linux x86-64 and macOS arm64 before publishing.
