# Development

[`cmd/bd`](../cmd/bd/) installs runtime services, handles `bd update`, `bd --version`, `bd daemon`, `bd ls`, `bd watch` and `bd recover`, and passes other arguments to `coding_agent.run_with_callbacks`. [`pkg/coding-agent`](../pkg/coding-agent/) is the application. Its directories share the `coding_agent` namespace:

- [`client/`](../pkg/coding-agent/client/) starts or connects to the per-home daemon. It maps daemon snapshots to the same chat renderer, editor and pickers as standalone mode. It sends actions through the daemon instead of running local turns or writing journals. [`server/`](../pkg/coding-agent/server/) owns the execution lock, Session routing and background work. `--no-daemon` selects the standalone event loop instead.
- [`core/`](../pkg/coding-agent/core/) owns project tools, the MCP catalog and dispatch policy, prompts, skills, settings, trust, session storage and replay, teammate rules and worker scheduling. Pass it the data it needs, not the interactive state or terminal widgets.
- [`runtime/`](../pkg/coding-agent/runtime/) contains the headless Session state machine, Agent ownership, project contexts and staged journal commits. [`server/`](../pkg/coding-agent/server/) and [`client/`](../pkg/coding-agent/client/) use [`protocol`](../pkg/protocol/) over a local Unix socket. The service negotiates read-only history access separately from conversation execution. The interactive client still owns execution.
- [`modes/interactive/`](../pkg/coding-agent/modes/interactive/) owns `App` and `Chat`, the event loop, commands, tabs, pickers and terminal output. It maps application events to [TUI components](../pkg/tui/). The [picker layout](../pkg/coding-agent/modes/interactive/picker_view.blood) sets the visible page size for both rendering and keyboard navigation. `Menu.page_start` centers the selection where possible. `Menu.render_items` draws the visible choices without the title or key hints.
- [`extensions/codemode/`](../pkg/coding-agent/extensions/codemode/) connects both CodeMode dialects to the four project tools and the shared MCP registry.
- [`extensions/mcp/`](../pkg/coding-agent/extensions/mcp/) owns MCP configuration, project approvals, credential storage, the CLI and connections. Both integrations are built into the application.

[`pkg/agent`](../pkg/agent/) owns the session state machine, context and input queues. It depends only on [`pkg/ai`](../pkg/ai/) for model and message types. Provider requests and responses belong in `ai`; team permissions and tool selection belong in `coding_agent`.

[`Transcript`](../pkg/tui/transcript.blood) indexes committed messages and the current preview separately. [Streaming replies](../pkg/tui/reply_stream.blood) reuse complete Markdown blocks. Table rows retain their cell positions across reflow. The interactive layer builds [terminal frames](../pkg/tui/paint.blood) from positioned display segments. The terminal owns the last successful frame, including the cursor. Keep naturally wrapped rows together when repainting. Invalidate the cache before writing outside the painter. OSC 7501 reports do not draw on the screen.

The offline [PTY suite](../scripts/bd-smoke.py) reconstructs the visible screen across writes. Use `chat_frame()` for visible text and cursor assertions, including screens with a hidden cursor. Check raw bytes separately for control sequences and retransmission. A key that does not change the display need not produce output.

[CodeMode](../pkg/codemode/) has three parts:

- [`host/`](../pkg/codemode/host/) is the `codemode.host` Blood package. It links [Wasmi](../pkg/codemode/host/engine/) and the [guest](../cmd/blood-script/) into `bd`. It starts a fresh Wasm instance per program or, only with `--codemode blood`, probes and starts the optional runner. It validates both protocols. Each bundled script has one VM owner. The dispatcher receives the ID, name and JSON arguments for each call. It shares a deadline across admission, execution and tools only when the script sets `timeout_ms`. Separate queue and tool limits still apply. The compiled runner retains its 120-second deadline. The handler validates [guest requests](codemode.md#guest-abi-v1) and checks the configuration directory before each action. Only `root` and agents added with `/agent new` can use the tool.
- [`runtime/`](../pkg/codemode/runtime/) contains the optional Linux installer, compiler adapter, guest bindings and Wasmtime runner.
- The [`codemode` package](../pkg/codemode/package.blood) at the directory root is the interpreter used by both the guest and standalone worker. It requires no capabilities. [`cmd/codemode`](../cmd/codemode/) implements the worker's JSON Lines protocol without depending on `codemode.host` or the optional runtime.

## Update a Blood dependency on `coding_agent`

The old dependency grant for project tools alone no longer covers the application. If your Blood workspace depends on `coding_agent`, add `.Env`, `.Net`, `.Scheduler`, `.Stdio` and `.Tty` to the existing `.Clock`, `.Fs`, `.Process` and `.Random` capabilities in both the caller's `caps` and its `Dep.caps`. Set `allow_ffi: true` on the dependency for the external editor's `bd_editor_interrupt` signal handler and the linked engine. Callers of `coding_agent.run` must also depend on `codemode.host` with `allow_ffi: true` and provide `codemode.host.ScriptEngine`. See [the CLI manifest](../cmd/bd/package.blood) for the complete grant.

`coding_agent.run` and `coding_agent.run_with_callbacks` require `std.sys.Net` and `std.sys.Unix` for daemon IPC. `coding_agent.run` uses manual browser returns. For automatic returns, call `coding_agent.run_with_callbacks` with a `coding_agent.LoginCallbacks` layer. The [bd layer](../cmd/bd/login_listener.blood) uses `.Net` in `cmd/bd`. The library uses it for daemon IPC. The model tools have no network grant. Start the listener before opening a browser. Return false if binding fails. Poll without blocking, return the full redirect URL, and release both sockets on stop and layer teardown.

These are package grants. They do not change the services required by individual tool functions or the permissions that `bd` gives to model tools. If you only run `bd`, no migration is needed.

If you call `tui.Terminal.open` directly, pass the standard input descriptor: `tui.Terminal.open(std.os.from_raw(0))?`. Calling `std.os.from_raw` requires `std.os.Libc` and an `ffi` declaration in the caller's manifest. The terminal releases the descriptor without closing it. For mock terminals, pass a virtual descriptor from `std.os.Fd.virtual(0)` instead.

## Check the workspace

Install the [build prerequisites](../README.md#build-from-source) and check the [runtime requirements](../README.md#quick-start). Run these commands from the repository root on Linux. Use `-o` to put the binaries in `bin/` instead of the repository root:

```sh
blood pkg fetch
blood check
blood build cli.main -o bin/codemode-worker
blood build host.main -o bin/host
bash scripts/build-bd.sh
BLOOD_NO_VERDICT_CACHE=1 blood test
blood lint
```

Run `bash scripts/build-bd.sh` before native host tests, including after changing the interpreter. It builds `bin/blood-script.wasm` without SIMD, embeds it in the locked Rust static library and links that library into `bin/bd`. On macOS, the WebAssembly build uses `BLOOD_CC` and `BLOOD_WASM_LD` if set. For each tool without an override, it prefers the Homebrew executable if available, then `clang` or `wasm-ld` on `PATH`. If `wasm-ld` is still missing, it looks for the linker bundled with the active Rust toolchain.

The integration tests launch `./bin/codemode-worker` and `./bin/host` and inspect `/proc`. Rebuild both binaries before running the tests. Like [CI](../.github/workflows/ci.yml), disable cached test results so the tests use the current binaries and example scripts.

On both platforms, run `uv run --no-project scripts/test-bd-daemon.py` after building `bin/bd`. It checks concurrent startup, protocol negotiation, read-only history, recovery after SIGKILL, restart, stop, SIGTERM and cleanup in a temporary home.

Both daemon scripts require Python assertions. Do not run them with `-O` or `PYTHONOPTIMIZE`.

Test the default chat and the standalone opt-out with real pseudoterminals:

```bash
blood build daemon_fixture.main -o bin/bd-daemon-fixture
uv run --no-project scripts/test-bd-terminal.py
```

The script starts two production clients in a temporary home, checks the daemon instance ID and Session subscriptions, and tests `--no-daemon` against a listening socket. It checks the default chat layout at 91×48, compact help at 42×12, key bindings, model and history pickers, and keyboard and mouse tab switching with unsent drafts. A local HTTP server on `127.0.0.1` simulates a llama.cpp router. The test signs in, submits a prompt, detaches before the response, resumes and forks the conversation. No external account is required.

The command matrix compares shared and standalone chat in separate temporary homes at 110×24. It checks inline reports during streaming, account input boundaries, trust, configured and empty MCP menus, saved model lists, simulated router changes and manual compaction. It also checks short and narrow layouts. Use the loopback fixtures, not real credentials or downloads.

The fixture uses the same socket, Session runtime, file tools and client adapter with an offline scripted model. It checks legacy journal ownership, detach, reconnect and read-only access. While a request is blocked, neither SIGTERM nor a stop request can discard it. A third client checks the result after detach. The script also tests history after a restart.

Both CodeMode dialects use the managed project's tool environment. Nested calls recheck the project directory, trust and approval settings. The compiled callback tests do not require the optional Linux runner.

The chat client negotiates the optional `interactive` capability separately from the required capabilities. Tests must cover both peer versions. Use `session/inspect` for on-demand reports, not extra fields in each snapshot. The fixture limits each JSON-RPC message to 16 MiB before the newline. Use `protocol.json_size(value)` to count bytes in an encoded JSON value, excluding the JSON-RPC envelope. It reserves 12 MiB for the encoded input queue and 2 MiB for an inline preview. Larger previews use pages. A branch or fork that cannot return its draft in a receipt fails before changing history. A tool row selects the end of its completed group. If a preference changed but the daemon could not confirm the save or reload, check the setting and use `/reload`.

If the saved provider or model is unavailable, the fixture shows the history but blocks new input and peer wakeups. Select a replacement with `/model PROVIDER MODEL` before sending. Session switches check the destination configuration before changing the journal or the current Session. If the restored history has no model selection, the fixture uses the startup settings. This includes a fork at the first prompt, even if the source later changed models. A Session switch preserves a pause from interrupted history across unloads.

The fixture rejects a stale fork before creating a recovery guard. When copying all branches it preserves each branch's provider, model and thinking level. The copy fails if it cannot preserve a branch's model selection. This includes a blank copy with an explicit saved model but no delivered message. After recovery, `/tree` cannot change branches until the next save records the interrupted tool results. An independent `/fork` can still select an earlier prompt.

A child's `/new` keeps the current provider, model and thinking level. For this operation and a `/fork` at the first prompt, private Session metadata preserves the inherited choice across unloads. Select a model explicitly if an older blank fork lacks this information or the model no longer supports the inherited thinking level. Changing the model on a blank Session saves the selection separately from the inherited choice before acknowledging it. Reload and peer wakeups use the new selection. The first user input or peer message creates the journal and records the selected model and Session ID. A copy or fork gets its own ID. The daemon can read older journals without rewriting their headers.

While the tree is running, unloading an idle Session does not change its provider, model, thinking level or account. If the account changes, select a model again before allowing peer messages to start work. Group submissions check each recipient's login before saving any prompt.

If saving Agent metadata fails while waking a recipient, the sender and affected recipients stay blocked together. A controller can confirm abandonment after their workers stop. Interrupt a fully saved run if it is waiting for MCP discovery or its model worker returned only an error. A failed automatic summary with no response does not block abandonment once the run finishes or you interrupt it. Pending inputs, unsaved results and unrelated unsaved work still block abandonment.

If spawning an Agent, starting a new Session or forking replaces a guard but the directory sync fails, abandonment requires a match on file identity and contents and a successful sync. If a queue save fails during a worker call, a successful storage recheck does not restart the interrupted sequence. The run stops before any remaining tool calls.

Recovery confirmation locks the affected guard, Agent metadata file and journals exclusively. It checks shared directory identities before and after the sync without holding directory locks throughout the operation. If a directory changes or a writer holds its lock during a check, inspect the guard again.

An abandoned tree leaves a recovery guard. Until explicit recovery succeeds, other loaded trees in the same project reject new work and pause new dispatches. The scheduler checks for a pending review before dispatch, including after another Session finishes saving. Automatic MCP discovery and reconnects also pause during review. Running CodeMode scripts cannot start another project or MCP tool call during that time. Clients can still read history, check receipts and interrupt runs. Other projects can continue.

A separate crash test uses the fixture's `serve-managed` mode to run a fixed Bash command in the temporary project. The test kills the server, checks that the child still answers through a private pipe, and verifies that the replacement server blocks a prompt. It lets the child exit before it confirms recovery. The resumed history must show an interrupted call without a replay. A second pair of terminals tests an image approval with a dummy account. The observer claims control after the first terminal detaches. It checks that the old approval is rejected and denies the current request. The test never generates an image. These offline checks do not replace the production TUI smoke tests.

On Apple silicon Macs, build the binaries as above and run `BLOOD_NO_VERDICT_CACHE=1 blood test cmd/bd pkg/agent pkg/coding-agent pkg/codemode/host pkg/mcp pkg/protocol` instead of the full Linux suite. These tests check self-updates, the configuration directory, project tools, MCP, CodeMode host, skills and session storage. On macOS, `bd` uses volume and file IDs to access open files and directories on APFS. It checks each ID before use. On Linux, it uses `/proc/self/fd`. Blood callers of `coding_agent.local_bash` must provide both `std.sys.Fs` and `std.sys.Process`.

For [provider login](provider-login.md), also run `BLOOD_NO_VERDICT_CACHE=1 blood test pkg/ai/oauth*_tests.blood pkg/ai/login_modes_tests.blood pkg/tui/input_tests.blood`. The CLI tests bind only ephemeral loopback ports. The Linux `uv run --no-project scripts/bd-smoke.py` tests use a private network namespace, fake desktop commands and fake curl. If the namespace has no IPv4 loopback, the automatic callback test reports a skip. Do not count a skip as a successful browser return.

To run only the standalone interpreter tests, use `blood test pkg/codemode/*_tests.blood --engine vm`. This does not require either executable. `blood test pkg/codemode` also selects the native host tests.

Run `prek install` once from the repository root to run `blood check` and `blood lint` on the whole workspace before each commit. Both hooks block the commit on any `warning` or `advice`, even if Blood exits successfully. Run `prek run --all-files` to apply the same checks manually.

If Blood warns that it ignores the workspace's `.blood/` directory, move that legacy directory outside the checkout and rerun the hooks. Blood 0.0.23 uses the user cache by default.

## Update the AI model catalog

Use Node.js and a trusted local installation of `@earendil-works/pi-ai` **1.12.0** with its dependencies. From the workspace root, set `pi_ai` to the package directory, not its `dist` directory:

```sh
pi_ai="$HOME/.bun/install/global/node_modules/@earendil-works/pi-ai"
node scripts/ai-catalog.mjs "$pi_ai" --check
node scripts/ai-prices.mjs "$pi_ai" --check
```

Both checks run offline. The first checks the [Blood catalog](../pkg/ai/catalog.blood) and [inventory and reasoning levels](ai-models.md): 44 built-in providers, 1,767 chat, 92 image and 122 classifier entries. The second checks the [price table](../pkg/ai/prices.blood) and each chat entry's price reference: 1,625 priced entries and 605 distinct rate profiles. The dynamic llama.cpp list is separate.

To regenerate, run **both** commands without `--check`, then repeat the checks. Review changes to APIs, endpoints, credentials, reasoning levels and price tiers. For a new snapshot, update both scripts' version checks, the [catalog tests](../pkg/ai/models_tests.blood), [pricing tests](../pkg/ai/pricing_tests.blood) and affected docs. Run the [workspace checks](#check-the-workspace); the tests build requests with dummy credentials.

## Verify provider and model commands offline

Compare [first-login defaults](../pkg/coding-agent/modes/interactive/providers.blood) with `defaultModelPerProvider` in `@earendil-works/pi-coding-agent` 1.12.0 `dist/core/model-resolver.js`. The built-in catalog alone does not describe Pi's account methods or extensions. Check [account sign-in](provider-login.md) separately. Do not use a personal Pi or bd configuration.

At an authentication screen change, discard the remaining events from that read and call `terminal.discard_partial_paste()` on the open `tui.Terminal`. The decoder ignores the rest of a bracketed paste that started before the change. Test both a split opening marker and a split closing marker.

Run `uv run --no-project scripts/test-bd-export-legacy.py` to check legacy export with synthetic data. Never test a downgrade on your own files.

1. Build `bin/bd` and run `uv run --no-project scripts/bd-smoke.py` on Linux with Bubblewrap and user namespaces enabled. The test uses a temporary home, isolated network and scripted curl replies. `bd update` must reject a bad checksum and update the target of a symbolic link without starting chat. The test also checks that adding OpenAI keeps the Anthropic conversation, switching sends no request, and the next prompt carries earlier tool results to the selected provider. It also exercises logout, hidden input, ambiguous model IDs, shortcuts and restart.
2. Use [`bd_debug`](#debug-the-bd-terminal-from-pi) for interactive checks. Open `/model`, search for `gpt-5.4`, cancel, then compare `/thinking` and `/session` at normal and narrow widths. Use the PTY test for key sequences the debug tool cannot send.
3. Record the bd revision, Pi versions and enabled extensions, terminal dimensions, selected IDs and redacted settings changes. Never publish raw sign-in screens, credentials or callback URLs. The offline checks do not verify live sign-in, account access, billing, router operation or model downloads.

## Verify Codex media offline

Run the [workspace checks](#check-the-workspace) with Blood 0.0.30. On Apple silicon, use the native macOS build and test selection above, plus `BLOOD_NO_VERDICT_CACHE=1 blood test pkg/ai/codex*_tests.blood pkg/tui/input_tests.blood`. On Linux, run both [offline terminal checks](bd.md#offline-terminal-check) and `uv run --no-project scripts/test-bd-export-legacy.py`. Use only temporary homes, dummy logins, scripted provider and recorder responses and synthetic media. Never use personal settings or a real microphone in these tests.

- **Transport:** Check the [three contracts](ai.md#codex-images-and-transcription) separately. The [upload command](../pkg/ai/transport.blood) uses `/bin/sh` and `/bin/dd` to feed curl's configuration through `/dev/fd/4` and the binary body through stdin. Media uploads require HTTP/1.1 over TLS and suppress curl's `Expect: 100-continue` header. These settings prevent automatic retries after an HTTP/2 `REFUSED_STREAM` or HTTP 417. Chat keeps its existing protocol negotiation. `blood test pkg/ai/codex_media_tests.blood` uses the system Perl interpreter and curl to verify that a persistent HTTP/1.1 loopback server receives only one POST. On Linux and macOS, use dummy headers and an isolated loopback receiver. Compare the received bytes with a WAV containing NUL bytes and image JSON over 8 MiB. Check that secrets stay out of arguments, environment and files, audio stays in memory, and cancellation releases processes and descriptors. Do not raise chat limits.
- **Imagegen:** With another chat provider, check that login alone does not offer the tool. Enable it, decline a call, generate, edit, then disable it. Expect one media request per approved operation only, no image bytes in the chat result and no replay after restart. Check that legacy export drops `codex_imagegen` and keybindings without changing the originals.
- **Dictation:** With Imagegen off, check F8, rebind to Ctrl+R, then restore F8. Check the old key is inactive after each change. Check a second press after a reported key release. With no release event, repeat the shortcut and check the recorder exits but no audio is sent until Enter. Select a microphone with Enter, hold Enter through the start of recording, and confirm that no upload occurs. Cancel while recording and expect no upload. Cancel during transcription and check that a late response cannot change the draft. A successful stop inserts one undoable edit without submitting it. Hold Enter through the transcription response. Verify that no chat request is sent until a key release or a cursor move followed by a new Enter press.

Check account changes, failed requests and cancellation for both features. Compare request counts and inspect the synthetic journals and debug logs. Tool arguments belong in chat history, not debug logs. Keep separate offline results by version and platform. Passing these checks does not verify service access, charges or hardware.

## Codex media handoff

**External checks are unverified.** Maintainers must obtain [OpenAI confirmation](provider-login.md#codex-media-authorization) for each operation and its public release. Before a live test, require passing offline checks for that operation and the account holder's consent to the upload and possible quota use. Use bd's own `/login openai-codex` in an isolated project. Keep another chat model selected and verify it stays selected throughout.

For image tests, enable **/settings → Codex Imagegen → On** first and [review each call](bd.md#codex-imagegen) before approving it. For voice tests, platform testers need a terminal, microphone permission and the [platform recorder](bd.md#voice-dictation). Test cancellation **before** any voice upload on each platform. A local device check does not authorize a live test.

| Check | Action | Expected | Actual version / platform | Actual result / redacted error class |
| --- | --- | --- | --- | --- |
| Generate | Ask the agent for one image with a transparent background at a new path. | One new file with actual transparent pixels. | | |
| Edit | Name one non-sensitive image you own and a new output path. Ask the agent to change a detail. | One edited file. Original unchanged. | | |
| Recorder: macOS, native Linux, WSL2 | Repeat per platform. Check device selection and recording indicator. Start with F8, cancel with Esc. Repeat with Ctrl+R and after **Restore F8**. | Only the active key starts recording. FFmpeg exits. No upload or draft change. | | |
| Transcribe | With Imagegen off, dictate a brief non-sensitive phrase. Stop with the current shortcut or Enter. If prompted after stopping, confirm with the displayed key (Enter, or Space after selecting a microphone). | Editable text at the cursor. No chat submission. | | |

Record only the details in the two result columns. Never include credentials, account identifiers, paths, prompts, transcripts, audio, images or raw logs. Leave untested results blank. Do not claim support for an unverified operation or platform.

**Stop** if permission is withdrawn, access is denied, the protocol changes or the outcome is unclear. Do not repeat the request or switch credentials. Set Imagegen to **Off** or stop using dictation as applicable. Before downgrading, [export a compatible copy](bd.md#export-for-an-older-bd). Preserve saved logins, journals and published images. A rollback cannot recall uploads or guarantee a quota refund.

To revert one feature, remove its controls and tool declarations before its worker and API. Keep shared login handling. Check public API compatibility and rerun offline tests for old journals, chat, token refresh and the remaining feature.

## Verify steering in bd

[`agent.Session`](../pkg/agent/) returns pending tools before queued input. `peek_steer()` borrows the next eligible message without removing it. `bd` uses that message to check the request size, then calls `next_named` to record it only after the worker accepts the request. A retry reuses the original input.

After building `bin/bd`, run `uv run --no-project scripts/bd-smoke.py` on Linux with Bubblewrap and user namespaces enabled. These tests use `--no-daemon` and a legacy sessions directory. They check the requests, file changes, queue and tab states for user and teammate messages. They also check the picker search fields, project labels after resizing `/resume`, and which messages reach the model after `/tree`, `/fork` and `bd --fork ID`.

## MCP client and offline tests

Import the [bd MCP client](../pkg/mcp/) as `mcp_client`. Its runtime dependencies are Blood's `jsonrpc` and `regex`. The application owns the connection pool and credentials. See [server configuration and trust](bd.md#mcp-servers).

Blood's `mcp`, `mcp.client` and `mcp.testing` are **test-only** dependencies. The [compatibility test](../pkg/mcp/compatibility_tests.blood) records replies from an in-memory `mcp.testing.Pair` and replays them through bd's stdio client. It checks the requests that bd sends, including the page cursor and tool arguments. Keep the [malformed frame tests](../pkg/mcp/protocol_tests.blood) and the stdio and HTTP fixtures: the pair cannot simulate every invalid reply or transport failure.

bd negotiates the protocol version, validates tool pages and matches notifications to acknowledged subscription IDs. Blood 0.0.30 accepts older versions, skips malformed tools and omits the subscription ID from its `ListChanged` event.

bd handles OAuth discovery, challenges and callbacks. Preserve trailing slashes on non-root protected resource paths. Remove at most one trailing slash when building issuer metadata URLs. Require the full redirect URL, not just its query string. The [loopback tests](../pkg/coding-agent/extensions/mcp/auth_tests.blood) check the exact request sequence and that cancellation stops before token exchange.

- Probe `server/discover` for protocol `2026-07-28`. For a compatible legacy response, initialize `2025-11-25` instead. No tool call is a probe.
- For a stdio server, set `mcp_client.Config.cwd` to an absolute working directory and use an absolute `command` path. Leave `cwd` empty to use the caller's working directory. The child receives only `config.env`.
- Use `mcp_client.connect(config, deadline)`, then `client.list_tools(deadline)` before `client.call(name, arguments, deadline)`. Pass absolute monotonic nanoseconds. Consume the client with `client.close(deadline)` or `client.abort(deadline)`. Cleanup uses the time left, at most 50 ms for a stdio child to exit or 500 ms for an HTTP DELETE. The client always reaps a child. On normal shutdown, the application shares a 500 ms budget across servers and sends DELETE only for legacy HTTP sessions with valid settings and credentials. Abort closes stdin without sending a subscription cancellation and skips DELETE. A failed handshake also aborts without sending a DELETE.
- The application uses `mcp_client.connect_checked`, `client.list_tools_checked`, `client.call_checked`, `client.poll_checked` and `client.close_checked`. A callback checks the pinned settings, project approval and login before starting a stdio server or a curl process for discovery. It also checks before each write to curl or a stdio server. This includes replies to legacy server requests during a call or idle polling. The client checks again after waiting for a partial notification or a blocked pipe. If access changes, it stops without retrying.
- OAuth discovery and registration use `mcp_client.begin_login_checked`. Token exchange and refresh use `login.finish_checked` and `token.renew_checked`. The initial challenge probe reads the final HTTP headers without waiting for the server to close its response. The application checks the original directory and approved revision before exchanging or saving credentials. It also checks the login identity before exposing cached tools to `root` or a guest. If access changes while a model request or summary is queued, the worker stops rather than sending the old declarations.
- The local transport uses newline-delimited JSON and a separate process group. Streamable HTTP uses `/usr/bin/curl` over HTTP/1.1, JSON or request-scoped server-sent events (SSE). It does not open a persistent HTTP notification stream. The application polls stdio, refreshes lists on change and every 30 seconds, and checks again before dispatch. Interrupted calls never resume on another connection.
- During a `2025-11-25` SSE request, the client answers `ping` with an empty result and rejects unsupported server requests with `-32601`. It checks access again before each reply and uses the same endpoint, session and deadline. These replies do not repeat the tool call.
- For HTTP protocol `2026-07-28`, `x-mcp-header` on a string, boolean or safe integer in a static `properties` path maps the argument to an `Mcp-Param-*` header. Invalid or unreachable annotations exclude the tool. After a successful list, `client.unsupported_names()` returns the names excluded by the HTTP transport. The host counts only non-hidden exclusions. The schema validator, not the header scanner, reports malformed `properties`, `dependentSchemas` and `$defs` maps. Keys inside `examples`, `default`, `const` and `enum` are data, not annotations.
- `client.call` returns `Error.InvalidArguments` without sending `tools/call` if the input fails schema validation or cannot fit in HTTP headers. A mirrored integer must be between −9007199254740991 and 9007199254740991. The encoded header configuration must fit in 64 KiB. The client remains available for other calls.
- Limits include 4 MiB per stdio frame, 8 MiB per list, 128 pages and 1,024 tools per server. The registry keeps up to 2 MiB per server, including space for rejection records. Changes to rejection details update the menu without invalidating calls to unchanged tools. Model search ranks up to eight matches with BM25. Public names use up to 64 ASCII characters. Use the registry rather than parsing aliases. The registry compares schema objects independently of key order and whitespace. It preserves array order and numeric precision. A new login invalidates pending calls, but refreshing an access token preserves the login identity.
- Input schemas must have an object root. The [schema checks](../pkg/mcp/schema.blood) and [argument matcher](../pkg/mcp/schema_match.blood) share dialect selection. Both subsets support nested objects and arrays, types, `required`, `additionalProperties`, `enum`, `const`, lengths, exact decimal bounds, composition and conditions. Schemas and arguments have a 128 KiB limit each. In input schemas and arguments, a number can use up to 256 bytes with an explicit exponent from −4,096 to 4,096. A positive `multipleOf` can have up to 18 significant digits after removing leading and trailing zeros. Output schemas are descriptive. The original schema, including its dialect, contributes to tool identity.
  - JSON Schema 2020-12 (also used if `$schema` is absent) supports `prefixItems`, dependent rules and bounded acyclic local `#/$defs/name` references. Define `$defs` only at the root. Reference names can contain ASCII letters, digits, `_`, `-` and `.`. Other reference forms, including escaped JSON Pointer tokens, report `unsupported_keyword`. It does not accept `format`, `pattern` or `propertyNames`.
  - Draft-07 requires the root URI `http://json-schema.org/draft-07/schema#` with the final `#` optional. It rejects references, `definitions`, tuple-form `items` and newer keywords such as `prefixItems`. It checks `propertyNames` against decoded keys. Its [string checks](../pkg/mcp/schema_strings.blood) accept `uuid` and absolute `uri` with valid escapes and ports in the range supported by `std.url.parse_view`. These checks do not fetch URLs.
  - Draft-07 `pattern` supports a bounded subset: the standalone non-whitespace test `\S` or `^`-anchored ASCII expressions with optional `$`, positive character classes, groups, alternatives, escaped dots and slashes, and simple quantifiers. Counted repetitions apply only to individual atoms, with bounds up to 128. Patterns longer than 256 bytes or over the work budget fail closed. The client compiles each distinct pattern once per validation with Blood's non-backtracking Pike engine. Unsupported syntax, formats and keywords [exclude the tool](bd.md#check-skipped-tools) rather than weakening argument checks.

After the [workspace builds](#check-the-workspace), run these offline checks. Protocol tests use the system Perl interpreter and loopback listeners. No real credentials or external services are required.

```sh
BLOOD_NO_VERDICT_CACHE=1 blood test pkg/mcp pkg/coding-agent pkg/codemode/host pkg/ai
uv run --no-project scripts/bd-smoke.py
```

To inspect stdio discovery without a model, run this from the repository root on Linux. The temporary home keeps the personal configuration and the fake server's request log separate. The project starts empty.

```sh
(
  root=$PWD
  home=$(mktemp -d) || exit 1
  uvbin=$(command -v uv) || exit 1
  export HOME="$home"
  mkdir "$home/project" && cd "$home/project" || exit 1
  "$root/bin/bd" mcp add docs --exposure deferred -- "$uvbin" run --offline --no-project "$root/scripts/bd-mcp-fixture.py" docs "$home/log.jsonl"
  "$root/bin/bd" mcp list --json
  "$root/bin/bd" mcp remove docs
  printf 'Log: %s/log.jsonl\n' "$home"
)
```

Expect `connected` with four tools and no `tools/call`. The [fixture](../scripts/bd-mcp-fixture.py) also accepts `archive` or `draft` instead of `docs`. With `draft`, expect three visible tools: Draft-07 `lookup` and 2020-12 `control` register, and `unknown` reports `unsupported_dialect`. The bundled CodeMode smoke test checks that only the valid `lookup` call reaches the server. The [PTY suite](../scripts/bd-smoke.py) also configures `docs` and `archive`, hides `delete_page`, checks exact-name precedence and sends each `search` to its own server. It checks that only the next model request can use a search hit, and that a lost reply produces one server call, including after retry and resume.

## Verify bd CodeMode

The default offline PTY suite exercises the bundled interpreter. The Firecrawl fixture lists 41 visible tools and checks that discovery sends no tool actions. The state scenario runs independent reads, retrieves a saved preview, commits a cursor and uses it after restart. It checks that failed or interrupted runs do not overwrite the cursor. Use only the fixture accounts and disposable homes.

### Bundled release package

Build `bin/bd` as above on a clean Linux x86-64 or Apple silicon host **without** the optional runner. Use uv with Python 3.11 or later for the test driver. From the repository root, run:

```sh
(cd pkg/codemode/host/engine && cargo test --locked --release --target-dir target)
bash scripts/package-bd.sh
uv run --no-project --python 3.12 scripts/bd-smoke.py --packaged bin/bd-linux-x86_64.tar.gz
```

On macOS, pass `bin/bd-macos-arm64.tar.gz` instead. The package contains `bd` and the [engine notices](../pkg/codemode/host/engine/NOTICE). The installer needs only the executable. The guest and engine always change together.

The test serves local release files to the installer and uses a loopback mock provider. It checks the installed bytes, failed and successful upgrades, and runs outside the checkout with a new home and only `sleep` on the runtime path. It checks [dependent reads](codemode.md#blood-script-in-bd) at startup and after `/reload`, private intermediate data, cancellation during host Bash, journal order, no replay, and direct tools without the optional compiler. [ADR 0003](decisions/0003-bundle-the-blood-script-interpreter.md) describes the isolation boundary and budgets.

[CI](../.github/workflows/ci.yml) saves each archive, checksum and `packaged-smoke.log`. Require both platforms before release. The [release workflow](../.github/workflows/release.yml) uploads the tested archives only for the matching revision. For a missing asset, policy regression or duplicate action, stop rollout. Restore the previous verified binary, check direct tools and any installed compiled runner, and inspect completed actions before retrying. Do not rerun interrupted scripts automatically.

### Optional compiled Blood on Linux

To test `bd --codemode blood`, [install the optional Linux runtime](bd.md#install-the-optional-runtime). The installation under `/usr/local/lib/bd-codemode/` contains:

- `venv/bin/python` with the `wasmtime` Python package at `51.0.0`.
- `toolchain`, a symlink to the unpacked Blood 0.0.30 release at `/opt/blood`.
- Copies of `compiler.py`, `runner.py`, `guest.blood.txt`, `auto.blood.txt` and `yolo.blood.txt` from `pkg/codemode/runtime/`. Reinstall after changing these files. `bd` does not load scripts from the current project.

At startup and on `/reload`, only `bd --codemode blood` runs the installed `runner.py --probe` with `venv/bin/python -I -B`, an empty environment and `/` as the working directory. It requires exit status zero and no output on either stream within three seconds. The probe checks Wasmtime, both sets of bindings, the isolated compiler version and a Wasm link. It does not run a model program. When MCP is configured and enabled, `--probe-v2` also checks [the five new guest operations](codemode.md#discover-and-call-registered-tools). An old runner that passes only `--probe` can still use the four project tools.

Run these checks from the repository root as a non-root user:

```sh
uv run --no-project --python /usr/local/lib/bd-codemode/venv/bin/python python -B pkg/codemode/runtime/test_runner.py
uv run --no-project --python /usr/local/lib/bd-codemode/venv/bin/python python -B pkg/codemode/runtime/test_compiler.py /opt/blood
uv run --no-project scripts/bd-smoke.py
uv run --no-project scripts/bd-smoke.py --codemode
```

CI checks that `/usr/bin/bwrap` can create namespaces before starting the PTY tests. If the check fails and Ubuntu restricts unprivileged user namespaces, CI loads an AppArmor profile for the system Bubblewrap executable on the disposable runner and repeats the check. The installer does not change host policy.

The first two commands test the runner and compiler in the checkout. The offline terminal tests use a disposable project and scripted provider responses. The default run hides the optional runtime and exercises `blood-script`. `--codemode` requires the installation and runs Bubblewrap inside the test's own Bubblewrap environment. It fails if `bd` does not offer the tool.

The compiler tests run both a Blood program and a WAT fixture against scripted registry replies without a server. The `--codemode` PTY tests then require the installed files to match this checkout. Both guest paths must return `verified`, use the same nested arguments as the direct `get_index` call and leave the model's declarations unchanged after guest search. The WAT tests also check withdrawal, cancellation, the 32-request limit and lost replies. The application uses `codemode.host.reply_fits` to count the encoded envelope and escaped output. A reply that exceeds 320 KiB after escaping must reach the guest as a truncated error, and the next action must not reach the server. These fixtures use the same ABI v1 host functions.

The [four-tool example](codemode.md#read-write-edit-and-verify) runs in Auto and YOLO with both a compiled Blood guest and a WebAssembly text format (WAT) fixture. Each run must return one `verified` result, leave `template.txt` unchanged and write `DONE` to `out/report.txt`. WAT tests the same bridge and permissions, not a second model language. The Blood guest also tests both branches of the dependent reads: `yes` and `no` without the intermediate file contents in the next request or journal.

The [native/WASI parity test](codemode.md#run-the-cli-on-wasi) uses Node.js to run the standalone interpreter. It does not compile the model's program or test the `bd` bridge. Run it separately.

## Debug the bd terminal from Pi

Build `bin/bd` as above. On Linux, install Pi (tested with 1.12.0), uv, Python 3.11+ and Bubblewrap with user namespaces enabled. The first start can use the network to install `pyte` and `wcwidth` through uv.

Start Pi in the repository root and trust the project if you have reviewed its extensions. If Pi is already running, use **/reload in Pi** to load [`bd_debug`](../.pi/extensions/bd-debug.ts). Then ask, for example:

> Use bd_debug to open /help, resize to 42 columns by 12 rows, and check whether the scroll and exit hints still fit. Stop when done.

The tool runs the real local binary with `--no-daemon` in a [temporary terminal](../scripts/bd-debug.py) with an empty project, a separate home, a dummy login and debug logging on. The child has no network access. It cannot operate an existing bd session. Pi can still send tool inputs and results to its own provider. Do not enter secrets.

Each call controls the same terminal. For example, these are separate tool arguments, not shell commands:

```jsonl
{"action":"start","cols":42,"rows":12}
{"action":"send","text":"/help","keys":["Enter"],"waitFor":{"contains":"bd help","cursor":"hidden"}}
{"action":"diff","waitFor":{"contains":"Esc back","stableMs":80}}
{"action":"send","keys":["Esc"],"waitFor":{"absent":"bd help"}}
{"action":"send","text":"你好 👩‍💻","waitFor":{"cursor":{"col":10,"row":11}}}
{"action":"baseline"}
{"action":"send","keys":["Left"]}
{"action":"diff"}
{"action":"stop"}
```

The first `diff` compares the help screen with the startup screen. Check that `↑↓ scroll` and `Esc back` share a row. The second compares the editor before and after **Left**. The cursor moves from column 10 to 8 on row 11, across the joined emoji. No text changes.

- `start` sets the initial terminal size before launching bd. The defaults are 110 columns and 24 rows. To change the size later, supply both `cols` (1–240) and `rows` (1–100) to `resize`. If the size changes, `resize` waits for bd to redraw before it checks `waitFor`.
- `send` types text, then presses the listed keys. Only add `Enter` to submit. `screen` reads the current screen without typing.
- `baseline` saves the screen in memory and returns it. `diff` compares with this fixed reference or the startup screen. It returns JSON with `dimensions`, `status`, `cursor` and `pendingReplies` changes as `{before, after}`, or `null` when unchanged. Each entry in `changes` gives the 1-based `row` and text `before` and `after`. A missing row is `null`; a blank row is `""`. If `truncated` is true, some rows did not fit within 50 KiB. Use a smaller terminal.
- `log` returns the last 20 debug events (up to 32 KiB).
- `stop` discards the terminal, baseline and temporary files. Aborting a tool call, switching Pi branches or sessions, reloading Pi, or quitting Pi also closes it. After rebuilding bd, stop and start the tool to load the new binary.

### Wait for a screen

Screen actions and `diff` accept `waitFor` with a three-second timeout. A string searches the header and visible text. To avoid matching a word in your own prompt, use an object such as `{"status":"done","pendingReplies":0}`. All supplied conditions must match the same snapshot:

| Field | Condition |
|---|---|
| `contains`, `absent` | The visible text, without the header, must contain or exclude the substring. |
| `status` | Exact [OSC 7501 state](bd.md#activity-and-results): `idle`, `working`, `done`, `error` or `blocked:kind=auth`. |
| `cursor` | A 1-based `{"col":3,"row":11}` position or `"hidden"`. |
| `pendingReplies` | Number of live mock requests (0–2). Cancelled requests do not count. `reply` answers the foreground request first, then a summary request. |
| `stableMs` | Visible text, size, cursor, state and pending count must stay unchanged for 1–2999 ms. Like `diff`, this ignores styling. |

A timeout returns an error with the last screen. It leaves the terminal open and does not replace an existing baseline. Check the screen before resending input.

### Simulate a retry

Use `reply` with `text` for a normal reply. For an offline HTTP error, use `outcome: "http429"` or `"http500"` without `text`. During [retry backoff](bd.md#model-request-retries), bd is still `working` but has no request to answer. Wait for the next request or press **Esc** to stop it.

```jsonl
{"action":"start"}
{"action":"send","text":"Try again","keys":["Enter"],"waitFor":{"pendingReplies":1}}
{"action":"reply","outcome":"http429","waitFor":{"contains":"HTTP 429","status":"working","pendingReplies":0}}
{"action":"screen","waitFor":{"pendingReplies":1}}
{"action":"reply","text":"Recovered","waitFor":{"status":"done","contains":"Recovered"}}
{"action":"log"}
{"action":"stop"}
```

Check the log for a failed `model.finish` with `status: 429` and `retry_after_ms: 2000`, then a successful attempt.

Run the extension smoke test without a model:

```sh
pi -ne -e ./scripts/bd-debug-smoke.js --offline --no-session -p /bd-debug-smoke
```

## Measure startup, restart, and reply latency

For the standalone CodeMode worker, run `./bin/host measure` after building. These are example medians of 21 runs on Linux x86-64 with a Ryzen 9 7950X3D, Blood 0.0.22, Clang 21.1.8, and util-linux 2.41.3.

| Script / pause ID | Cold check | First call | Restart to ready | Reply to next event | Total tool time | Snapshot |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| lookup / 2 | 1,080 µs | 1,103 µs | 1,272 µs | 57 µs | 1 µs | 288 B |
| filter / 3 | 1,101 µs | 1,060 µs | 1,222 µs | 70 µs | 3 µs | 348 B |

Cold check and first call each start a fresh worker and include compilation. Restart includes closing the old worker, starting the new one, recompiling, and restoring. The [measurement code](../examples/host/measure.blood) includes local protocol overhead and reports in-memory tool time separately. It excludes build time and does not flush OS caches.

## Why does CodeMode use its own interpreter?

The standalone worker and `bd` both use the interpreter. Only the worker exposes snapshots. `bd` runs the interpreter inside Wasm and discards its state after each program. Only `bd --codemode blood` compiles each program with Blood 0.0.30.

Blood 0.0.23 does not expose a way to save a running script and resume it in another process. Its [compiler test path](https://github.com/anomalyco/blood/blob/v0.0.23/compiler/check/try_catch_join_e2e_tests.blood#L212) checks and links source into Blood's intermediate representation. [`eval_run`](https://github.com/anomalyco/blood/blob/v0.0.23/compiler/eval/interp.blood#L2314) returns an answer or a failure, while the [private execution loop](https://github.com/anomalyco/blood/blob/v0.0.23/compiler/eval/interp.blood#L2772) owns the instruction position and stack. CodeMode keeps that state in its own `Run` so it can save it at a tool call.

The [compiler package](https://github.com/anomalyco/blood/blob/v0.0.23/compiler/package.blood) also requires capabilities the core does not have. To reproduce this boundary, run the following in a new, empty temporary directory with Blood 0.0.23. The final command should reject the dependency because it requires `.Net`.

```sh
curl -fsSL https://codeload.github.com/anomalyco/blood/tar.gz/refs/tags/v0.0.23 -o source.tar.gz
tar xzf source.tar.gz --strip-components=1 blood-0.0.23/compiler blood-0.0.23/pkg/core blood-0.0.23/pkg/binfmt blood-0.0.23/pkg/diff blood-0.0.23/pkg/verify
mkdir probe
echo 'Workspace { members: ["compiler", "pkg/*", "probe"] }' > workspace.blood
echo 'Package { name: "probe", caps: [], deps: [Dep { name: "blood" }] }' > probe/package.blood
echo 'namespace probe; pub fn pause(h: blood.eval.Heap) -> u64 { h.cells.len() }' > probe/probe.blood
blood check probe/
```

## Releases

For user-facing changes, use [Changenote 0.18.0](https://github.com/changenote/changenote/releases/tag/v0.18.0) or later. For example:

```sh
changenote add update-cli --package codemode --bump patch --message "Update the CLI."
changenote status
```

Commit the note instead of editing versions by hand. On pushes to `main`, the [release workflow](../.github/workflows/release.yml) manages a release PR. The [configuration](../.changenote/config.json) keeps the library and CLI at the same version and excludes the test host.

The [packaging action](../.github/actions/package-bd/action.yml) copies the version from `pkg/codemode/package.blood` to `cmd/bd/version.blood` in the CI checkout. Keep `dev` in the source tree. CI checks `bin/bd --version` and saves the corresponding tag in `bd-tag` with the tested archive. The release job checks that tag against the Changenote release before upload. The updater verifies the archive against its `.sha256` file and installs only `bd`, not `CODEMODE-NOTICE`.
