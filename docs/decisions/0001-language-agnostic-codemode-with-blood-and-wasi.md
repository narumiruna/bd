# Make bd CodeMode language-agnostic with Blood as the first WASI guest

**Status: Accepted.** This decision describes the architecture for `bd`. It does not change the [existing CodeMode worker](../codemode.md) or add a tool to `bd` yet.

## Context and problem statement

A model should be able to write one short program that calls several `bd` tools, uses one result to decide what to do next, and returns only the final answer to the model. For example, it could read `workspace.blood`, check the compiler version against `README.md`, and return the paths that need an update.

The [current interpreter](../../pkg/codemode/) supports a subset of Blood syntax and adds JavaScript-style promises. Its [WASI build](../codemode.md#run-the-cli-on-wasi) compiles the **interpreter**, not the model's program. Extending that interpreter would make `bd` responsible for tracking Blood syntax and semantics. We want to use the official Blood compiler without making Blood a requirement of the tool protocol.

## Considered options

1. **Extend the existing interpreter.** It can save a running script at a tool call and resume it in another worker, but each new language feature needs interpreter support.
2. **Run native Blood programs.** This gives us the official language, but native programs can access host resources directly unless we isolate them separately.
3. **Run WebAssembly guests through WASI.** This adds compilation and runtime costs, but lets different languages share one execution environment and one tool protocol.

## Decision outcome

Choose **WebAssembly (Wasm) with the WebAssembly System Interface (WASI)**. For Blood, compile the **model's program** with the official compiler targeting `wasm32-wasip1`. Blood is the first supported language, not the definition of CodeMode.

- **Language adapter:** Prepare the program entry point, provide typed tool bindings, build the guest module, and report compiler diagnostics. Blood syntax and types stay here.
- **WASI runtime:** Run the guest with a private standard input and output channel. Do not grant direct access to project directories, host environment variables, or the network.
- **`bd` host:** Define the language-neutral messages for tool requests, replies, errors, and final results. Validate every request against the calling agent's permissions and tool schemas before dispatch. Own cancellation, resource limits, and tool activity reporting.

WASI provides the I/O interface, not the tool API. For example, `Tools.read` is a Blood binding that sends a request to `bd`. Another language can use a different function name or error model without changing how `bd` authorizes or executes `read`.

## Consequences

- A new language must supply a compatible guest and pass the same host protocol tests. It must not require a separate tool dispatcher or permission system. This decision does not commit us to a second language.
- Treat both source and compiled modules as untrusted. Isolate compilation separately from execution. Bound compilation time, guest memory, execution time, tool calls, and output. WASI alone does not enforce these limits.
- A guest can wait for a tool reply while its instance stays alive. This does not preserve the existing interpreter's cross-process snapshots. Do not replay interrupted programs automatically: a tool may already have run.
- The production runtime, message format, and initial tool list remain open. The [WASI smoke test](../../scripts/wasi-smoke.mjs) is a test harness, not a runtime selection.

## Confirmation

Verify that a Blood guest can use one project read to select a second read and return only the computed result. Repeat the same protocol test with a fixture guest built without Blood. Both must receive the same authorization decisions, reject disallowed operations before dispatch, and stop on cancellation or budget exhaustion.
