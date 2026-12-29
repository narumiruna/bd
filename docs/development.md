# Development

[`cmd/bd`](../cmd/bd/) installs runtime services and passes the command-line arguments to `coding_agent.run`. [`pkg/coding-agent`](../pkg/coding-agent/) is the application. Its directories share the `coding_agent` namespace:

- [`core/`](../pkg/coding-agent/core/) owns project tools, prompts, skills, settings, trust, session storage and replay, teammate rules and worker scheduling. Pass it the data it needs, not the interactive state or terminal widgets.
- [`modes/interactive/`](../pkg/coding-agent/modes/interactive/) owns `App` and `Chat`, the event loop, commands, tabs, pickers and terminal output. It maps application events to [TUI components](../pkg/tui/).
- [`extensions/codemode/`](../pkg/coding-agent/extensions/codemode/) connects the optional CodeMode runner to the four project tools. This is built into the application, not a dynamically loaded plugin.

[`pkg/agent`](../pkg/agent/) owns the session state machine, context and input queues. It depends only on [`pkg/ai`](../pkg/ai/) for model and message types. Provider requests and responses belong in `ai`; team permissions and tool selection belong in `coding_agent`.

[CodeMode](../pkg/codemode/) has three parts:

- [`host/`](../pkg/codemode/host/) is the `codemode.host` Blood package. It probes and starts the runner, validates the private protocol and enforces the deadline. For each call it passes the ID, name, raw JSON arguments and shared deadline to the application handler. The handler validates [guest requests](codemode.md#guest-abi-v1) and checks the configuration directory before each action. Only Main can use the tool.
- [`runtime/`](../pkg/codemode/runtime/) contains the installer, compiler adapter, guest bindings and Wasmtime runner.
- The [`codemode` package](../pkg/codemode/package.blood) at the directory root is the standalone interpreter. It requires no capabilities. [`cmd/codemode`](../cmd/codemode/) implements the worker's JSON Lines protocol without depending on `codemode.host` or the optional runtime.

## Update a Blood dependency on `coding_agent`

The old dependency grant for project tools alone no longer covers the application. If your Blood workspace depends on `coding_agent`, add `.Env`, `.Scheduler`, `.Stdio` and `.Tty` to the existing `.Clock`, `.Fs`, `.Process` and `.Random` capabilities in both the caller's `caps` and its `Dep.caps`. Set `allow_ffi: true` on the dependency for the external editor's `bd_editor_interrupt` signal handler. See [the CLI manifest](../cmd/bd/package.blood) for the complete grant.

These are package grants. They do not change the services required by individual tool functions or the permissions that `bd` gives to model tools. If you only run `bd`, no migration is needed.

## Check the workspace

Install the [build prerequisites](../README.md#build-from-source) and check the [runtime requirements](../README.md#quick-start). Run these commands from the repository root on Linux. Use `-o` to put the binaries in `bin/` instead of the repository root:

```sh
blood pkg fetch
blood check
blood build cli.main -o bin/codemode-worker
blood build host.main -o bin/host
blood build bd.main -o bin/bd
BLOOD_NO_VERDICT_CACHE=1 blood test
blood lint
```

The integration tests launch `./bin/codemode-worker` and `./bin/host` and inspect `/proc`. Rebuild both binaries before running the tests. Like [CI](../.github/workflows/ci.yml), disable cached test results so the tests use the current binaries and example scripts.

On Apple silicon Macs, build the binaries as above and run `BLOOD_NO_VERDICT_CACHE=1 blood test pkg/coding-agent pkg/codemode/host` instead of the full Linux suite. These tests check the configuration directory, project tools, CodeMode host, skills and session storage. On macOS, `bd` uses volume and file IDs to access open files and directories on APFS. It checks each ID before use. On Linux, it uses `/proc/self/fd`. Blood callers of `coding_agent.local_bash` must provide both `std.sys.Fs` and `std.sys.Process`.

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

1. Build `bin/bd` and run `uv run --no-project scripts/bd-smoke.py` on Linux with Bubblewrap and user namespaces enabled. The terminal test uses a temporary home, isolated network and scripted curl replies. It checks that adding OpenAI keeps the Anthropic conversation, switching sends no request, and the next prompt carries earlier tool results to the selected provider. It also exercises logout, hidden input, ambiguous model IDs, shortcuts and restart.
2. Use [`bd_debug`](#debug-the-bd-terminal-from-pi) for interactive checks. Open `/model`, search for `gpt-5.4`, cancel, then compare `/thinking` and `/session` at normal and narrow widths. Use the PTY test for key sequences the debug tool cannot send.
3. Record the bd revision, Pi versions and enabled extensions, terminal dimensions, selected IDs and redacted settings changes. Never publish raw sign-in screens, credentials or callback URLs. The offline checks do not verify live sign-in, account access, billing, router operation or model downloads.

## Verify steering in bd

[`agent.Session`](../pkg/agent/) returns pending tools before queued input. `peek_steer()` borrows the next eligible message without removing it. `bd` uses that message to check the request size, then calls `next_named` to record it only after the worker accepts the request. A retry reuses the original input.

After building `bin/bd`, run `uv run --no-project scripts/bd-smoke.py` on Linux with Bubblewrap and user namespaces enabled. The offline terminal tests check the requests, file changes, queue and tab states for user and teammate messages. They also check which messages reach the model after `/tree`, `/fork` and `bd --fork ID`.

## Verify bd CodeMode

Build `bin/bd` as above and [install the optional Linux runtime](bd.md#install-the-optional-runtime). The installation under `/usr/local/lib/bd-codemode/` contains:

- `venv/bin/python` with the `wasmtime` Python package at `51.0.0`.
- `toolchain`, a symlink to the unpacked Blood 0.0.25 release at `/opt/blood`.
- Copies of `compiler.py`, `runner.py`, `guest.blood.txt`, `auto.blood.txt` and `yolo.blood.txt` from `pkg/codemode/runtime/`. Reinstall after changing these files. `bd` does not load scripts from the current project.

At startup and on `/reload`, `bd` runs the installed `runner.py --probe` with `venv/bin/python -I -B`, an empty environment and `/` as the working directory. It requires exit status zero and no output on either stream within three seconds. The probe checks Wasmtime, both sets of bindings, the isolated compiler version and a Wasm link. It does not run a model program.

Run these checks from the repository root as a non-root user:

```sh
uv run --no-project --python /usr/local/lib/bd-codemode/venv/bin/python python -B pkg/codemode/runtime/test_runner.py
uv run --no-project --python /usr/local/lib/bd-codemode/venv/bin/python python -B pkg/codemode/runtime/test_compiler.py /opt/blood
uv run --no-project scripts/bd-smoke.py
uv run --no-project scripts/bd-smoke.py --codemode
```

CI checks that `/usr/bin/bwrap` can create namespaces before starting the PTY tests. If the check fails and Ubuntu restricts unprivileged user namespaces, CI loads an AppArmor profile for the system Bubblewrap executable on the disposable runner and repeats the check. The installer does not change host policy.

The first two commands test the runner and compiler in the checkout. The offline terminal tests use a disposable project and scripted provider responses. The default run hides the optional runtime. `--codemode` requires the installation and runs Bubblewrap inside the test's own Bubblewrap environment. It fails if `bd` does not offer the tool.

The [four-tool example](codemode.md#read-write-edit-and-verify) runs in Auto and YOLO with both a compiled Blood guest and a WebAssembly text format (WAT) fixture. Each run must return one `verified` result, leave `template.txt` unchanged and write `DONE` to `out/report.txt`. WAT tests the same bridge and permissions, not a second model language. The Blood guest also tests both branches of the dependent reads: `yes` and `no` without the intermediate file contents in the next request or journal.

The [native/WASI parity test](codemode.md#run-the-cli-on-wasi) uses Node.js to run the standalone interpreter. It does not compile the model's program or test the `bd` bridge. Run it separately.

## Debug the bd terminal from Pi

Build `bin/bd` as above. On Linux, install Pi (tested with 1.12.0), uv, Python 3.11+ and Bubblewrap with user namespaces enabled. The first start can use the network to install `pyte` and `wcwidth` through uv.

Start Pi in the repository root and trust the project if you have reviewed its extensions. If Pi is already running, use **/reload in Pi** to load [`bd_debug`](../.pi/extensions/bd-debug.ts). Then ask, for example:

> Use bd_debug to open /help, resize to 42 columns by 12 rows, and check whether the scroll and exit hints still fit. Stop when done.

The tool runs the real local binary in a [temporary terminal](../scripts/bd-debug.py) with an empty project, a separate home, a dummy login and debug logging on. The child has no network access. It cannot operate an existing bd session. Pi can still send tool inputs and results to its own provider. Do not enter secrets.

Each call controls the same terminal. For example, these are separate tool arguments, not shell commands:

```jsonl
{"action":"start"}
{"action":"send","text":"/help","keys":["Enter"]}
{"action":"resize","cols":42,"rows":12}
{"action":"send","keys":["Esc"]}
{"action":"send","text":"Say hello","keys":["Enter"]}
{"action":"reply","text":"Hello!","waitFor":"Hello!"}
{"action":"log"}
{"action":"stop"}
```

- `send` types text, then presses the listed keys. Only add `Enter` to submit. A model request waits for a simulated `reply` or cancellation with `Esc`.
- `screen` returns the current text, terminal size, [program status](bd.md#activity-and-results) and cursor position without typing. Joined emoji such as 👩‍💻 occupy one grapheme cluster, so you can check the text and alignment that follow them. Screen actions accept `waitFor` to wait up to three seconds for a substring. `log` returns the last 20 debug events (up to 32 KiB).
- `stop` discards the terminal and temporary files. Aborting a tool call, switching Pi branches or sessions, reloading Pi, or quitting Pi also closes it. After rebuilding bd, stop and start the tool to load the new binary.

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

Only the standalone worker uses this interpreter. The `bd` tool compiles each program with Blood 0.0.25 and does not support snapshots.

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
