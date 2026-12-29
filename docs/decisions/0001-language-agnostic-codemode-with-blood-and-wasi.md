# Make bd CodeMode language-agnostic with Blood as the first WASI guest

**Status: Partly superseded by [ADR 0003](0003-bundle-the-blood-script-interpreter.md).** Compile each model program only for explicitly selected `blood`. Keep the Wasm isolation and host function requirements for the bundled interpreter.

## Context and problem statement

A model should be able to write one short program that calls several `bd` tools, uses one result to decide what to do next, and returns only the final answer to the model. For example, it could read `workspace.blood`, check the compiler version against `README.md`, and return the paths that need an update.

The [current interpreter](../../pkg/codemode/) supports a subset of Blood syntax and adds JavaScript-style promises. Its [WASI build](../codemode.md#run-the-cli-on-wasi) compiles the **interpreter**, not the model's program. Extending that interpreter would make `bd` responsible for tracking Blood syntax and semantics. We want to use the official Blood compiler without making Blood a requirement of the tool protocol.

## Considered options

1. **Extend the existing interpreter.** It can save a running script at a tool call and resume it in another worker, but each new language feature needs interpreter support.
2. **Run native Blood programs.** This gives us the official language, but native programs can access host resources directly unless we isolate them separately.
3. **Run WebAssembly guests through WASI.** This adds compilation and runtime costs, but lets different languages share one execution environment and one tool protocol.

## Decision outcome

Choose **WebAssembly (Wasm) with the WebAssembly System Interface (WASI)**. For Blood, compile the **model's program** with the official compiler targeting `wasm32-wasip1`. Blood is the first supported language, not the definition of CodeMode.

### Use host functions for tool calls

Keep WASI for standard runtime services. Use **custom Wasm host functions** for tool requests, replies, errors, and the final result. These are functions that `bd` supplies to the guest when it creates the Wasm instance.

This replaces the [original choice of a private stdin/stdout channel](https://github.com/narumiruna/bd/pull/68) for new guests. Standard streams are easy to connect across languages, but using stdout for the protocol requires every guest to keep ordinary output separate from messages. With host functions, printing a line that looks like a tool request cannot trigger a call. The existing worker keeps its [JSON Lines protocol](../codemode.md#try-the-json-lines-protocol).

- **Language adapter:** Prepare the entry point, build the guest, and report compiler diagnostics. Map typed tool bindings to the shared host functions. Keep language-specific types and error handling out of the host interface.
- **Wasm runtime:** Expose only the approved WASI and `bd` imports. Do not grant direct access to project directories, host environment variables, or the network.
- **`bd` host:** Validate each request against the tool schema and the calling agent's permissions before dispatch. Enforce resource limits, handle cancellation, and report tool activity.

For example, the Blood binding `Tools.read` submits a request through the bridge. `bd` checks the path and calls its existing `read` tool. The binding converts the reply into a Blood value or error. Other languages can use the same bridge without adopting Blood syntax or types.

## Consequences

- A new language must supply a compatible guest and pass the same host protocol tests. It must not require a separate tool dispatcher or permission system. This decision does not commit us to a second language.
- Treat both source and compiled modules as untrusted. Isolate compilation separately from execution. Bound compilation time, guest memory, execution time, tool calls, and output. WASI alone does not enforce these limits.
- A guest can wait for a tool reply while its instance stays alive. This does not preserve the existing interpreter's cross-process snapshots. Do not replay interrupted programs automatically: a tool may already have run.
- The bridge needs a shared binary interface. The exact function signatures, data encoding, buffer ownership, and handling of asynchronous replies remain open. The host must check guest memory ranges and payload sizes before reading or writing data.
- The production runtime and initial tool list remain open. The [WASI smoke test](../../scripts/wasi-smoke.mjs) tests the existing worker, not the new bridge.

## Confirmation

Run the same checks with a Blood guest and a fixture guest built without Blood:

1. Use one project read to select a second read. Return only the computed result to the model.
2. Print a valid-looking tool request to stdout. Verify that `bd` dispatches no tool.
3. Submit a disallowed request or an invalid memory range through the bridge. Verify that `bd` rejects it before dispatch, regardless of the guest language.
4. Cancel a run or exhaust its budget. Verify that `bd` stops the guest and dispatches no further calls.
