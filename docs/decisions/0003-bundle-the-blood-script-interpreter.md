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

Use `language: "blood-script"` for Main by default. Await dependent calls, use object arguments and handle rejections with `catch`. Only an explicit result or output instruction publishes a value. The host checks the output quotas and validates images and private file references before use. This is not full Blood or JavaScript. Keep the installed Linux compiler available only through `bd --codemode blood` with `language: "blood"`. Never try the other runtime on error. Keep the standalone worker and direct tools independent.

Validate the embedded module lazily. Share only the engine and module. Each call has new memory, interpreter state, fuel and permissions. Only the versioned private source, call and result bridge and `wasi_snapshot_preview1.proc_exit` are available. No stdio, files, environment, sockets or general WASI implementation. A request suspends the guest. The engine checks memory ranges, sizes and frame order before handing a request to the host dispatcher. Only the dispatcher may act on the project, run host Bash or use the MCP registry. Submit up to 32 pending requests per instance with a 64 MiB aggregate byte limit. One owner resumes the suspended instance with each matching completion. Keep the run ID separate from the call ID. Group up to four compatible actions, not four interpreter threads. Never export snapshots or replay a call.

Bound Wasm linear memory to 256 MiB per instance and admit at most two instances per process. Limit source to 8 MiB and each bridge message to 64 MiB. Renew fuel in slices so the host can check cancellation between slices and around dispatch. Limit first-in, first-out admission to 60 seconds or the earlier request deadline. No default deadline applies to embedded scripts. Keep per-tool limits and the optional compiled runner’s 120-second timeout. Drop queued requests, cancel and join workers and close the VM before releasing its slot. This does not undo completed calls.

Limit output to 100,000 items, 16,777,216 UTF-16 units of text and base64, and 64 MiB of encoded data. Apply a separate preview budget of 10,000 estimated tokens by default. Keep complete saved outputs in a private, temporary directory. Only the originating chat can read the references. Write mixed text and image results in one versioned journal record with the original call ID and status.

Load only the selected conversation branch's committed JSON into a fresh instance. Limit one encoded value to 262,144 UTF-16 units and all keys and encoded values to 1,048,576. Send changes on a private channel of the same bridge. Match the chat, journal position and invocation, validate the changes in the host and commit only after appending the complete successful result. Never put this metadata in the provider history.

The live guest does not serialize its continuation on each wait. Apply the standalone worker's smaller budgets only to durable executions. Keep stack-depth checks, validate dispatch independently, and fail a trap or exhausted budget without switching to native execution.

## Consequences and confirmation

- The executable grows, but an atomic replacement also upgrades or rolls back the entire runtime. No asset lookup, downloads or cleanup of old Linux installations.
- The prototype guest was 764,288 bytes. A cold Linux x86-64 release-mode engine test, including module validation, a suspended read and a final string, took 14 ms and peaked at 7,152 KiB RSS for the test process. These are observations, not service guarantees.
- Engine fixtures refuse stdout and ambient imports, invalid ranges and runaway guests. [Host fixtures](../../pkg/codemode/host/script_tests.blood) check dependent reads, edits, both Bash schemas, registered tools, errors, cancellation and fresh runs. Require the [packaged checks](../development.md#verify-bd-codemode) on Linux x86-64 and macOS arm64 before publishing.
