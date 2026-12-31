# CodeMode guide

1. **[blood-script in bd](#blood-script-in-bd) (default):** `bd` runs short scripts with the bundled interpreter. No setup is required.
2. **[Compiled Blood in bd](#blood-guests-in-bd) (optional, Linux):** Start `bd --codemode blood` to compile each program to WebAssembly (Wasm) with the official Blood compiler.
3. **[Standalone worker](#examples):** `codemode-worker` interprets a subset of Blood with Promise support. It can save a snapshot at a tool call and resume in another process. See [Connect a host](#connect-a-host), the [script reference](#script-reference) and [Run the CLI on WASI](#run-the-cli-on-wasi).

## blood-script in bd

Start `bd` or `bd --codemode blood-script`. `main` and agents you add with `/agent new` get `codemode(language, code)` at startup and after `/reload`. Set `language` to `"blood-script"` and supply the script itself as `code`. This experimental Blood subset is not JavaScript or full Blood. Await **one tool at a time** and return a string. Do not start calls in parallel, leave calls pending or use the standalone worker's synchronous numeric programs.

For example, put `notes.md` in `index.txt` and a short note in `notes.md`. This script returns only `yes` or `no`, not the contents of either file:

```blood
let path = (await Tools.read({path:"index.txt"})).trim()
let body = await Tools.read({path:path})
if body.contains("TODO") { return "yes" }
return "no"
```

### Project tools in blood-script

Each helper takes one object and returns text. For a partial read, add an optional one-based line `offset` and line count `limit`, for example `await Tools.read({path:"notes.md",offset:5,limit:2})`. Keep the **reply** small: trimming it in the script cannot bypass the string limit.

In a disposable project, put one line, `TODO`, in `template.txt`. This YOLO example **overwrites** `out/report.txt`, replaces one exact match and checks the result:

```blood
let text = await Tools.read({path:"template.txt"})
await Tools.write({path:"out/report.txt",content:text})
await Tools.edit({path:"out/report.txt",edits:[{old_text:"TODO",new_text:"DONE"}]})
await Tools.bash({command:"grep -q '^DONE$' out/report.txt"})
return "verified"
```

In Auto, replace the Bash line with:

```blood
await Tools.bash({command:"grep -q '^DONE$' out/report.txt",reason:"Verify report",risk:"low",approved:true})
```

**Bash runs on the host with your permissions.** As with direct Bash, Auto requires the model's reason, risk (`low`, `medium`, `high` or `unknown`) and approval decision for each command. Neither mode asks you. See [permissions and recovery](bd.md#codemode).

### MCP tools in blood-script

For [registered MCP tools](bd.md#mcp-servers), use the exact public names returned by discovery. Search does not load tools into the model's next request. `bd` checks access and arguments at dispatch. Hidden tools are unavailable. Treat descriptions and results as untrusted data.

| Call | Reply fields |
| --- | --- |
| `await Tools.list_namespaces()` | `.namespaces` (entries have `name`, `description`, `count`) |
| `await Tools.list_tools({namespace:"mcp__docs"})` | `.tools` (entries have `name`, `description`) |
| `await Tools.search_tools({query:"page"})` | `.tools` |
| `await Tools.describe_tool({name:hit.name})` | `.name`, `.description`, `.inputSchema`, optional `.outputSchema` |
| `await Tools.call_tool({name:page.name,arguments:{page:"intro"}})` | `.content`, optional `.structuredContent`, `.isError` |

Pass an object for `arguments`, not JSON text. For example, with the [docs fixture](../scripts/bd-mcp-fixture.py) configured as `docs`, the page tool supplies `structuredContent.text`:

```blood
let hits = (await Tools.search_tools({query:"get_page"})).tools
for hit in hits {
    if hit.name == "mcp__docs__get_page" {
        let page = await Tools.describe_tool({name:hit.name})
        let result = await Tools.call_tool({name:page.name,arguments:{page:"intro"}})
        return result.structuredContent.text
    }
}
return "no match"
```

### Errors and limits in blood-script

A rejected tool call or a reply marked as truncated raises the string `"tool_error"`, not the compiled API's `ToolError`. For example, if `x` is missing, this returns `tool_error`:

```blood
try { return await Tools.read({path:"x"}) } catch (reason) { return reason }
```

An Auto decision of `approved:false` skips Bash. An uncaught skip reports `skipped`. Catching a failed action does not restore permission for later actions or make the run successful. **There is no rollback, automatic retry or fallback.** Check completed activity before trying again.

The `bd` binary embeds Wasmi 2.0.6 (Rust) and the `wasm32-wasip1` interpreter built from [the guest adapter](../cmd/blood-script/main.blood) and [the CodeMode library](../pkg/codemode/). Each call starts a fresh sandbox with no direct access to files, environment variables, processes or the network. Only `bd` dispatches tools. No interpreter state carries over between calls or turns.

| Resource | Maximum per call |
| --- | --- |
| Source | 4,096 UTF-8 bytes |
| Each string, including text replies and the final result | 1,024 UTF-8 bytes |
| Container size, nesting depth, JSON values | 64 items per container, 32 levels, 1,024 values |
| Structured argument, structured reply or suspended state | 16 KiB each |
| Logical memory | 64 KiB |
| Tool calls and interpreter steps | 32 calls, 10,000 steps |
| Wasmi fuel and Wasm memory | 500 million fuel units, 64 MiB |
| Elapsed time including tool dispatch | 120 seconds |

## Blood guests in bd

**Optional compiled API only.** After [Linux setup](bd.md#install-the-optional-runtime), start `bd --codemode blood`. Only [writers](bd.md#work-with-multiple-agents) can call `codemode`. The bundled interpreter does not accept these programs. Set `language` to `"blood"` and `code` to the body of `priv fn run() -> str needs { Bridge } fails { ToolError }`. Supply a nonblank body without NUL bytes, not a package or a `main` function. These examples show the `code` argument. Each call starts a new program, called a **guest**. The worker's Promise API and snapshots are not available.

### Use one read to choose the next

Put `notes.md` in `index.txt`. Put `TODO` and some other text in `notes.md`.

```blood
let path = Tools.read("index.txt")?.trim()
let body = Tools.read(path)?
if body.contains("TODO") { return "yes" }
return "no"
```

The guest makes two reads. The model gets one result, `yes`. Remove `TODO` and the result is `no`. Neither read automatically adds its contents to the conversation.

### Read, write, edit and verify

In a disposable project, create `template.txt` with one line, `TODO`. This example **overwrites** `out/report.txt`. In YOLO, use:

```blood
let text = Tools.read("template.txt")?
let _ = Tools.write("out/report.txt", text)?
let _ = Tools.edit("out/report.txt", [Edit { old_text: "TODO", new_text: "DONE" }])?
let _ = Tools.bash(r#"grep -q '^DONE$' out/report.txt"#)?
return "verified"
```

In Auto, replace just the `Tools.bash` line with:

```blood
let _ = Tools.bash(r#"grep -q '^DONE$' out/report.txt"#, "Verify report", "low", true)?
```

In both cases, the four tools run once each, in order. The original stays unchanged. The report contains `DONE` and the model gets `verified`, not the file contents or the Bash exit status. **Bash runs on the host with your permissions, outside the Wasm sandbox.** Auto is the model's decision, not a user confirmation. See [permissions, data sharing and recovery](bd.md#codemode).

### Blood bindings

The [guest template](../pkg/codemode/runtime/guest.blood.txt) supplies these types and signatures. Do not repeat them in `code`.

```blood
priv struct Edit { old_text: str, new_text: str }
priv struct ToolError { status: str, output: str, truncated: bool }

priv fn Tools.read(path: str, offset: Option<u64> = .None, limit: Option<u64> = .None) -> str needs { Bridge } fails { ToolError }
priv fn Tools.write(path: str, content: str) -> str needs { Bridge } fails { ToolError }
priv fn Tools.edit(path: str, edits: Vec<Edit>) -> str needs { Bridge } fails { ToolError }
```

The active approval mode selects exactly one Bash signature. [YOLO](../pkg/codemode/runtime/yolo.blood.txt):

```blood
priv fn Tools.bash(command: str) -> str needs { Bridge } fails { ToolError }
```

[Auto](../pkg/codemode/runtime/auto.blood.txt):

```blood
priv fn Tools.bash(command: str, reason: str, risk: str, approved: bool) -> str needs { Bridge } fails { ToolError }
```

- `read` returns project text only. Omitted ranges become `null`. For example, `Tools.read("notes.md", .Some(5), .Some(2))?` requests up to two lines starting at line 5 and includes the range header. A literal `Error:` in a file is not an error status. Images and extra read grants for external skills are unavailable.
- `write` creates missing directories and replaces the whole file. `edit` applies a nonempty list of exact, unique, non-overlapping replacements to one original file. The [direct file tool rules](bd.md#what-bd-can-access) still apply.
- `bash` starts in the project with no interactive input. It returns the exit status and combined stdout and stderr. Auto requires a nonblank reason, one of `low`, `medium`, `high` or `unknown` for risk, and a boolean for each command. `false` produces `skipped` without starting Bash.

`?` propagates `ToolError` for a non-`ok` reply or `truncated: true`. A read or Bash result over 2,000 lines or 50 KiB can be truncated. Use `catch` to handle a read error or an Auto skip and continue. If a write, edit or Bash command returns `error`, `bd` still permits reads but skips later actions. Catching that failure cannot turn the outer call into a success. Cancellation stops the run. **No step rolls back earlier effects, and `bd` does not automatically replay a run.**

### Discover and call registered tools

When a writer has access to Model Context Protocol (MCP) tools and a compatible [Linux runtime](bd.md#install-the-optional-runtime), a guest can look up and call registered tools. A **namespace** groups tools by source, such as `mcp__docs`. Use the exact names from discovery. Do not construct names from server settings or split a name to select a destination.

| Blood expression | Result |
| --- | --- |
| `Tools.list_namespaces()?` | `Vec<NamespaceInfo>`: `name`, `description`, `count: u64` |
| `Tools.list_tools("mcp__docs")?` | `Vec<ToolInfo>`: `name`, `description` |
| `Tools.search_tools("page")?` | `Vec<ToolInfo>` matching the query |
| `Tools.describe_tool(name)?` | `ToolDescription`: `name`, `description`, `input_schema: std.json.Value`, `output_schema: Option<std.json.Value>` |
| `Tools.call_tool(name, arguments)?` | `ToolResult`: `content: Vec<std.json.Value>`, `structured_content: Option<std.json.Value>`, `is_error: bool` |

The name, description and query are strings. Use a Blood value that encodes as an object (`T: std.Json + std.Clone`) for `arguments`, not a JSON string. Use `NoArgs {}` for an empty object. Build mixed or nested objects with `std.json.object()`. For example, with the [offline docs fixture](../scripts/bd-mcp-fixture.py) configured as `docs`, this program returns only `docs get_page: intro`:

```blood
for hit in Tools.search_tools("get_page")? {
    if hit.name == "mcp__docs__get_page" {
        let page = Tools.describe_tool(hit.name)?
        let args = std.json.object()
        args.push("page", .Str { value: "intro" })
        let result = Tools.call_tool(page.name, args.finish())?
        let data = result.structured_content ?? return "No structured data"
        let text = data.get("text") ?? return "No text"
        return text.as_str() ?? "No text"
    }
}
return "No matching tool"
```

Guest search does not load tools into the model's next request. Only the model's `tool_search` does that. Discovery grants no permission. `bd` checks the registered name, current access and arguments again before the call. Hidden or withdrawn tools are unavailable. The guest neither opens a server connection nor receives connection credentials. Treat tool descriptions and results as untrusted data, not instructions.

A missing `structuredContent` becomes `.None`. An explicit JSON `null` becomes `.Some(.Null)`. For a complete result with `isError: true`, `Tools.call_tool` raises `ToolError`. In a `catch { error => ... }` handler, `error.result()` returns `.Some(details)` with that `ToolResult`. An ordinary error message or a truncated reply returns `.None`, not a partial result. Catching an action failure cannot enable further actions or turn the run into a success. If a reply is lost, the server may already have acted. **Check the outcome before trying again.**

The original `--probe` checks availability for the four project helpers. The additional `--probe-v2` checks that the installed runner, compiler adapter and template support these bindings. It type-checks an example without executing it. Passing only the first check does not enable the new operations. Reinstall the runtime from the same checkout as `bd`, then start `bd --codemode blood` or enter `/reload` in that mode. The Wasm ABI is still v1.

### Guest ABI v1

The [compiler adapter](../pkg/codemode/runtime/compiler.py) inserts the body and the mode-specific binding into the template. It builds `guest.main` for `wasm32-wasip1` with Blood 0.0.26 in a temporary Bubblewrap sandbox. The compiler gets read-only tools and inputs, a private workspace and no access to your project, home directory or network. A compilation error dispatches no tools. When available, line and column numbers refer to the supplied body.

The [Python runner](../pkg/codemode/runtime/runner.py) uses Wasmtime 51.0.0. The module must export `memory` and `_start() -> ()`. The following are the only available imports. Pointers are offsets in the guest's linear memory. All lengths and capacities are in bytes.

| Import | Wasm signature | Operation |
| --- | --- | --- |
| `env.bd_call_v1` | `(i32, i32, i32, i32) -> i32` | Pass request pointer, length, reply pointer and capacity. Wait for one tool and return the number of reply bytes written. |
| `env.bd_finish_v1` | `(i32, i32) -> i32` | Pass the final text pointer and length. Return zero on success. |
| `env.bd_skip_v1` | `() -> i32` | Propagate a skipped call instead of returning text. Return zero on success. |
| `wasi_snapshot_preview1.fd_write` | `(i32, i32, i32, i32) -> i32` | Accept and discard writes to stdout and stderr. Neither stream can issue a tool call or supply the result. |
| `wasi_snapshot_preview1.proc_exit` | `(i32) -> ()` | Exit the guest. A nonzero status fails the run. |

The guest owns the buffers. Before dispatch, the runner checks the memory ranges, budgets, request format and space for a full 320 KiB reply. It copies the request, waits for the host, then checks the reply range again before copying the reply. Read only the returned byte count. An invalid buffer or protocol error stops the run without retrying the tool.

`bd_call_v1` exchanges UTF-8 JSON objects, not Blood data structures. For example, this request and reply occupy separate buffers:

```json
{"name":"read","args":{"path":"index.txt","offset":null,"limit":null}}
```

```json
{"status":"ok","output":"notes.md\n","truncated":false}
```

The reply has a `status` (`ok`, `error`, `skipped` or `interrupted`), string `output` and boolean `truncated`. Do not rely on receiving an `interrupted` reply: `bd` stops the run on cancellation.

For `read`, `write`, `edit` and `bash`, `args` uses the binding's parameter names and `output` is plain text. The five optional operations share the same import. For these operations, the binding decodes the JSON **inside** `output`:

| `name` | Example `args` | Example decoded `output` |
| --- | --- | --- |
| `list_namespaces` | `{}` | `{"namespaces":[{"name":"mcp__docs","description":"Docs","count":3}]}` |
| `list_tools` | `{"namespace":"mcp__docs"}` | `{"tools":[{"name":"mcp__docs__get_page","description":"Get page"}]}` |
| `search_tools` | `{"query":"page"}` | `{"tools":[{"name":"mcp__docs__get_page","description":"Get page"}]}` |
| `describe_tool` | `{"name":"mcp__docs__get_page"}` | `{"name":"mcp__docs__get_page","description":"Get page","inputSchema":{"type":"object"},"outputSchema":{"type":"object"}}` |
| `call_tool` | `{"name":"mcp__docs__get_page","arguments":{"page":"intro"}}` | `{"content":[{"type":"text","text":"Intro"}],"structuredContent":{"text":"Intro"},"isError":false}` |

`outputSchema` and `structuredContent` are optional. A complete tool error uses `status: "error"` and JSON with `isError: true`. Other errors carry a message, not a tool result. A string starting with `Error:` does not determine status. If the encoded reply to a registered operation exceeds 320 KiB, `bd` sends a short error with `truncated: true` instead of partial JSON. The guest can catch this error. The server may already have acted. Do not repeat the call.

The runner rejects duplicate JSON keys at any level of the request. It forwards the original number tokens without rounding, including numbers such as `1e400` outside the range of `f64`. It rejects `NaN`, `Infinity` and `-Infinity`. Use `std.json.Value` for exact numbers; converting one to `f64` can lose precision. Omitted properties and explicit `null` are different.

The runner assigns consecutive call IDs starting at 1 on its [private channel to `bd`](../pkg/codemode/host/protocol.blood). Neither `op` nor `id` is a guest field. Only the listed operations are allowed. To call a registered tool, set `name` to `call_tool` and `args.name` to the public tool name. The guest cannot choose a role, approval mode or project root, manage agents, invoke `tool_search` or nest `codemode`.

`bd_finish_v1` takes raw UTF-8 text, not JSON. Submit it exactly once, even for an empty string. To propagate a skip instead, call `bd_skip_v1` once when the last tool reply was `skipped`. In either case, return normally or exit with zero. A nonzero exit is an error even after a skip. A missing result, repeated submission, call after submission, trap or timeout fails the run.

### Guest limits

| Resource | Maximum per `codemode` call |
| --- | --- |
| `code` / final text | 16 KiB of UTF-8 each |
| Wall time | 120 seconds total, including compilation, lookups, tool waits and Bash. No command or server timeout extends this deadline. |
| Compilation / Wasm module | 45 seconds / 4 MiB |
| Wasmtime fuel / linear memory | 500,000,000 fuel units / 64 MiB |
| Sequential requests | 32 total, including all lookups |
| Encoded guest requests | 128 KiB each, 1 MiB total |
| Private runner request line | 256 KiB, excluding the newline |
| Encoded replies | 320 KiB each including the private envelope and JSON escaping, up to 10 MiB across 32 calls |

To check the bindings without an MCP server, run these [checkout tests](../pkg/codemode/runtime/test_compiler.py) from the repository root after Linux setup. They use a fixture catalog and compare a compiled Blood guest with a guest written in WebAssembly text format (WAT). WAT is a test fixture, not another model language.

```sh
uv run --no-project --python /usr/local/lib/bd-codemode/venv/bin/python python -B pkg/codemode/runtime/test_compiler.py /opt/blood \
  CompilerTests.test_extended_probe_requires_bindings CompilerTests.test_same_bridge_for_blood_and_wat CompilerTests.test_structured_reply_status
```

See [Verify bd CodeMode](development.md#verify-bd-codemode) for the complete suites and the terminal checks that use the **installed** runtime.

## Examples

The rest of this guide describes the **standalone interpreter**, not `bd`. A **worker** runs the script. The **host** authorizes and runs tools, saves the worker's state at a tool call, and delivers the result. The host can replace a worker while a call is pending.

Build `./bin/codemode-worker` and `./bin/host` as shown in [Development](../README.md#development). Run these commands from the repository root:

```sh
./bin/host lookup  # 44
./bin/host filter  # 2
```

Both examples replace the worker while a call is pending. The host prints only the final number.

### How `lookup` gets 44

The [lookup script](../examples/lookup.blood) uses the result of one call to compute the next argument. The example host doubles each input.

```blood
let first = Tools.lookup(7)
first + Tools.lookup(first + 1)
```

```mermaid
sequenceDiagram
    participant A as Worker A
    participant H as Host
    participant B as Worker B
    H->>A: Start script
    A->>H: Call 1 — lookup(7)
    H->>A: Reply 14
    A->>H: Call 2 — lookup(15) + snapshot
    Note over H: Save snapshot and stop A
    H->>B: Restore script and snapshot
    B->>H: Ready for reply 2
    H->>B: Reply 30
    B->>H: Done — 14 + 30 = 44
```

The snapshot already contains `14` and the position of the next instruction. Worker B waits for `30` instead of requesting either lookup again.

### How `filter` keeps its place

The [filter script](../examples/filter.blood) counts documents that contain `TODO`:

```blood
let paths = Tools.list()
let hits: u64 = 0
for path in paths {
    if Tools.read(path).contains("TODO") { hits = hits + 1 }
}
hits
```

The host restarts the worker during the second `read`. Because the snapshot preserves the loop position and `hits`, the host handles one `list` and three `read` calls in total. Two documents match. All three live in memory; the script cannot access the filesystem.

### Run tools concurrently

With Promise syntax, each `Tools` call returns a promise. The host can run independent calls at the same time. This [script](../examples/promises.blood) lists the available paths, then requests every read in one batch:

```blood
let paths = await Tools.list()
Promise.allSettled(paths.map(path => Tools.read(path)))
```

Try it with two paths. Reply to the second read first:

```sh
./bin/codemode-worker <<'JSON'
{"op":"start","source":"let paths = await Tools.list(); Promise.allSettled(paths.map(path => Tools.read(path)))","allow":["list","read"]}
{"op":"resume","id":1,"value":["a","b"]}
{"op":"resume","id":3,"error":true}
{"op":"resume","id":2,"value":"TODO"}
JSON
```

The final `value` keeps the input order:

```json
[{"status":"fulfilled","value":"TODO"},{"status":"rejected","reason":"tool_error"}]
```

To use the first successful result instead, write `Promise.any([Tools.lookup(1), Tools.lookup(2)])`. The run can finish while a tool is still running. CodeMode cannot undo external effects.

### Query structured data

The host can supply a tool catalog instead of the three example tools. For the [search script](../examples/search.blood), send `"tools":[{"name":"search","input":"object","output":"object"}]` instead of `allow`. The script cannot add tools.

```blood
let page = await Tools.search({query: "TODO", limit: 3})
let hits = page.items.filter(row => row.open && row.score >= 2)
let first = hits.find(row => row.id == 7)
let total = hits.reduce((n, row) => n + row.score, 0)
{first: first, total: total, count: hits.length}
```

For a reply of `{"items":[{"id":7,"open":true,"score":2},{"id":8,"open":false,"score":9},{"id":9,"open":true,"score":3}]}`, the answer is `{"first":{"id":7,"open":true,"score":2},"total":5,"count":2}`. The host performs one search; filtering and aggregation run in the worker.

## Connect a host

- **From any language:** run [`./bin/codemode-worker`](../cmd/codemode/) as a child process and exchange JSON over standard input and output.
- **From Blood:** embed [`pkg/codemode`](../pkg/codemode/) directly. The library requires no capabilities.

[`examples/host`](../examples/host/) is a working example of the first approach. It supplies the tools and manages the worker processes.

### Try the JSON Lines protocol

Send one UTF-8 JSON object per line. Here the second line supplies the tool result that a host would normally compute after receiving the first response:

```sh
./bin/codemode-worker <<'JSON'
{"op":"start","source":"1 + Tools.lookup(7)","allow":["lookup"]}
{"op":"resume","id":1,"value":14}
JSON
```

The first response is a `call` with `id: 1`, `name: "lookup"`, `arg: 7`, and a `snapshot`. The second is:

```json
{"status":"done","value":15,"first":3,"pc":4,"steps":4,"used":32}
```

For synchronous scripts, `first` and `pc` identify the first instruction executed and the next instruction to run. For Promise scripts, they describe the first executed instruction and the position after the last instruction in this turn. A callback can resume at a different position. A turn without instructions keeps the previous position. `steps` and `used` count instructions and managed bytes across the entire run, including restarts.

| Operation | Send | Response |
| --- | --- | --- |
| `check` | `source`, `allow` or `tools` | `checked` without execution |
| `start` | `source`, `allow` or `tools`, optional `limits` and `compact` | `call`, `waiting`, or `done` |
| `restore` | Original `source`, original catalog, and saved `snapshot` in a fresh worker | `ready` with the pending ID or IDs, **not** another request |
| `resume` | Pending `id` and one of `value`, `error: true`, or `cancel: true` | `call`, `waiting`, `done`, or `failed` |
| `cancel` | No other fields | Ends the current wait with `failed` and code `cancelled` |

For Promise scripts, `waiting` has three fields the host must keep distinct:

- `calls`: **new** requests to authorize and dispatch once, each with `id`, `name`, and `arg`. A partial reply may produce no new requests.
- `pending`: **all** IDs that can still receive a reply, in issue order. Send one `resume` per ID, in any order.
- `snapshot`: the latest state, including earlier replies, suspended callbacks, and remaining work. On restore, `ready` returns `pending` without reissuing requests.

A tool request reaches the host only if the worker pauses. If the final result is ready in the same turn, the worker does not dispatch unused requests.

A pending promise does not require a pending tool. For example, `Promise.race([])` stays `waiting` with both lists empty. Cancel that run instead of polling it. After `done`, cancellation, or a terminal failure, stop delivering replies. Cancel any external work separately.

The [CLI tool table](../cmd/codemode/input.blood) recognizes `lookup(i32) → i32`, `list() → Vec<str>`, and `read(str) → str`. Include only authorized names in `allow`. Keep this channel private: snapshots can contain intermediate tool results.

### Host-defined tools

Send exactly one of `allow` or `tools` with each `check`, `start`, and `restore`. Each `tools` entry has a unique ASCII identifier `name` and required `input` and `output` tags. Use `none` for **no argument** (input only), `i32`, `u64`, `str`, or `strings` for the original scalar/list paths. The new tags are `object`, `array`, `bool`, `number`, `null`, or `json` (any data value). `none` takes zero arguments; `null` takes one explicit null. Both use `arg: null` on the wire. For multiple parameters, pass one named object. Shape tags check the root kind; the host must still check specific fields, permissions and business rules before executing a tool and delivering its reply.

Structured signatures use the extended interpreter: tool calls return promises even when no other Promise syntax appears. JSON Lines carries ordinary JSON, not strings containing JSON. In Blood, structured arguments and replies use `Value.Json` with one JSON document. Check `run.reply_kind(id)` before constructing a reply. Only data crosses the boundary; capabilities, functions, undefined, and promise handles are not valid tool arguments. Keep tool order and shapes unchanged for restore.

### Embed the Blood library

1. Pass the source and an ordered `Vec<codemode.Tool>` to [`codemode.compile`](../pkg/codemode/compile.blood). Each signature specifies a unique name, input kind (`.None` for no argument), and output kind. A `codemode.Fault` reports a code and a zero-based byte offset.
2. Call [`codemode.start(move program, limits)`](../pkg/codemode/run.blood). It returns a `Run` and an `Event`: `.ToolCall { id, name, arg }`, `.Waiting(calls)`, `.Done(value)`, or `.Failed(code)`. For `.Waiting`, dispatch only `calls`. Use `run.pending_ids()` or `run.accepts(id)` to check outstanding requests. Structured answers use `Value.Json(text)` with pre-encoded JSON.
3. To change workers at a call, save `run.dump()?`. Recompile the same source bytes with the same ordered signatures and call [`codemode.restore(move program, snapshot)?`](../pkg/codemode/snapshot.blood). Restore executes no script instructions.
4. Deliver the result with `run.resume(id, .Ok(value))?`. Use `.Error` for a rejected request or `.Cancel` to end the run. Handle the returned event as in step 2. Drop the `Run` to abandon a wait with no pending ID.

See the [library tests](../pkg/codemode/run_tests.blood) for a complete round trip and the [host implementation](../examples/host/fixture.blood) for authorization and process replacement.

### Keep state between turns

A worker holds **one** ordinary run or one session. Use separate workers for independent sessions. The host assigns a unique `session` ID and consecutive `turn` numbers (unsigned integers). Sessions always use the extended interpreter. For example, send these lines to `./bin/codemode-worker`:

```jsonl
{"op":"open","session":7,"allow":["lookup"]}
{"op":"eval","session":7,"turn":1,"source":"let x=1; fn add(n) { x=x+n; return x }; x"}
{"op":"save","session":7}
{"op":"eval","session":7,"turn":2,"source":"add(await Tools.lookup(x))"}
{"op":"resume","session":7,"turn":2,"id":1,"value":8}
{"op":"eval","session":7,"turn":3,"source":"x"}
{"op":"close","session":7}
```

Turn 1 returns `1`. Turn 2 requests `lookup(1)`. After the reply, turns 2 and 3 both return `9`. Send a reply only after checking that the call is pending and authorized.

| Operation | Fields in addition to `session` | Result |
| --- | --- | --- |
| `open` | `allow` or `tools` | `idle` at turn 0 |
| `eval` | Next `turn`, `source`, optional `limits` and `compact` | `done`, `waiting` or `failed` |
| `resume` / `cancel` | Current `turn`; for resume, a normal reply with `id` | Continue or abort this turn |
| `save` | None | `saved` with `turn` and opaque idle `state` (`S1`) |
| `load` | Saved `turn`, `state`, original catalog | `idle` in a fresh worker |
| `resume_turn` | Active `turn`, previous idle `state`, exact active `source`, latest `snapshot` and original catalog | `ready` with pending IDs, no dispatch |
| `reset` / `close` | None | Clear bindings without rewinding the counter / destroy the session |

For a replacement during turn 2, save the idle state **before** starting turn 2. Use that state and the latest waiting snapshot (`T1`, optionally compressed) in `resume_turn`. Do not re-evaluate the script. A stale session, turn or call ID cannot consume a pending reply. While waiting, a second evaluation, save, reset or close fails with `busy`. Cancel first.

In Blood, use [`open_session` or `load_session`](../pkg/codemode/session.blood), then `s.eval(turn, source)?`, `s.waiting(turn)?.dump()?`, `s.resume(turn, id, reply)?` and `s.save()?`. To continue a suspended turn, load the previous checkpoint and call `s.restore_turn(turn, source, snapshot)?`.

- Only successful turns commit. A preflight or initialization error (`Fault` in Blood) leaves the turn number unchanged. For example, if the byte budget cannot cover the root promise or its frame, retry the same turn with a larger budget. Once execution starts, failure (`Event.Failed`) or cancellation consumes that number but discards changes to bindings. This cannot undo external effects.
- Persist top-level data, undefined and directly bound functions, including named async functions. Resolve promises before storing their values. Handles, settlement records, escaping local closures and uninitialized declarations cannot be committed (`session_value`). Up to 64 top-level bindings and 16 KiB of saved state are allowed, including source fragments that introduce bindings. A rejected commit keeps the previous bindings.
- Limits apply per turn. Retained values count toward its managed-byte budget. Restore continues the original counters. The host must enforce an overall deadline, storage and lifetime quotas, recheck authorization and keep a fresh ledger keyed by session, turn and call ID across replacements. Never reuse session IDs or let the script supply checkpoints. Use a new session if the catalog changes.

### Optional snapshot compression

Use `run.dump_compact()?` or send `"compact":true` on each `start` or `resume` that should return a smaller snapshot. Restore accepts plain snapshots or `Z1:<raw byte count>:<unpadded Base64 of raw DEFLATE>`. Both the envelope and the decoded snapshot must fit 16,384 bytes. The worker keeps the original if the envelope does not reduce both storage and JSON wire bytes. Compression does not change logical limits, restore checks, or the trust model.

Run `./bin/host snapshots` for the median of 11 warm-worker trials per mode. Save includes compilation, execution to first pause, serialization and local JSON Lines I/O. Restore includes compilation in a fresh, warmed worker. Wire bytes include JSON quotes and escaping around the snapshot. Peak managed bytes are the cumulative counter at completion, not RSS. Compression trades CPU for size.

### What the host must protect

- **Snapshot integrity.** Restore only trusted snapshots from the same runtime build. The checksum in `B1` (synchronous), `P1` (Promise), `J1` (extended), `S1` (idle session), or `T1` (session turn) detects corruption, not forgery. Keep credentials and resource handles out of script data. There is no snapshot migration or replay fallback. The field-access parser fix changes instruction positions. This build rejects earlier Promise, extended and session checkpoints. If the source still compiles, a mismatched compiler identity returns `snapshot`. Otherwise, restore can report the preflight error first. Finish or cancel those runs on the original worker build.
- **Call identity.** Store the run ID, pending call IDs, source, signatures, deadline, and snapshot together. Keep the original until the next transition succeeds. Reject stale snapshots and recheck permissions before restore, dispatch, and resume.
- **External effects.** Keep a call log. If a tool might already have completed, check its outcome before retrying. CodeMode does not retry calls or guarantee exactly-once tool execution.

The example host keeps state in memory. It survives worker restarts, not a crash of the host itself.

## Script reference

Use ASCII identifiers and separate statements with a newline or semicolon. Keep the opening `(` of a call or `[` of a subscript on the same line as its receiver. End a synchronous script with a numeric expression.

| Supported | Rules |
| --- | --- |
| Numbers | Nonnegative decimal literals default to `i32` unless the context selects `u64`. Addition checks for overflow. |
| Variables | `let` with optional `: i32` or `: u64`. Only numeric variables can be reassigned. |
| Strings and lists | Plain UTF-8 literals in synchronous scripts; the extended interpreter also accepts JSON escapes. No interpolation. |
| Control flow | `for path in paths { … }`, `if text.contains("literal") { … }`, and extended conditions below. |
| Tools | Static `Tools.name()` or `Tools.name(argument)` calls. No imports, dynamic tool names, or FFI. |

### Data expressions

- Object literals use identifier or JSON string keys. Access fields with `obj.key` or `obj["key"]`. Keys are unique after decoding and retain insertion order. A missing key is `undefined`, distinct from `null`. Keys such as `map`, `length`, `then`, and `promise` are ordinary object data. On lists and strings, `length` is an `i32` count of entries or UTF-8 bytes. Calling a built-in method requires parentheses.
- Use `true`, `false`, `!`, `+`, `< <= > >=`, `== !=`, `&&`, and `||` in that precedence order. Logical operators short-circuit and return booleans. Equality does not coerce text to numbers. Containers compare by identity. Only numbers with numbers and strings with strings support ordering. Use `if condition { ... } else { ... }`. Preflight checks tool references even in skipped branches.
- `filter` and `find` call a synchronous predicate with `(value, index, array)`. Return a boolean. `find` stops at the first match and returns undefined on a miss. `reduce` calls `(accumulator, value, index, array)` in order, starting with the supplied initial value or the first element. Reducing an empty array without an initial value is a type error. These callbacks cannot issue tools or return promises. For asynchronous work use `await Promise.all(items.map(...))` first.
- JSON integer tokens range from `-9223372036854775808` through `18446744073709551615`. Decimal and exponent forms retain their spelling for output and compare by decimal digits, not rounded floats. They must pass the finite `f64` range check and use an exponent between −10,000 and 10,000. Numeric tokens are at most 1,024 bytes. Addition is checked `i32` or `u64` arithmetic. A `json` or `number` reply can appear on either side of `+` if both operands have the same integer type. The worker checks the decoded integer width before passing a reply to an `i32` or `u64` tool. Strings and decimals are not converted.
- Each structured tool document is limited to 16 KiB, 1,024 expanded values, 32 container levels, 64 entries per container, and 1,024 UTF-8 bytes per decoded key or string. Repeated references count at each occurrence. The 1,024-value limit (`node_limit`) applies to tool arguments and replies, not final results. Final results charge every emitted byte, including repeated lists, against `output`. The snapshot and total managed-byte limits are separate.

### Functions, errors and text

Use `fn name(a, b) { return ... }` or `async fn name(a, b) { return await ... }`. Declarations take effect in order. A function captures live bindings, including its own name for recursion. Parameters can shadow outer bindings. Missing arguments are undefined, extra arguments are ignored, and falling through returns undefined. All frames share one budget; active calls are limited to 32 nested frames.

[Recover from a failed lookup](../examples/recover.blood):

```blood
async fn lookup(n) {
    try { return await Tools.lookup(n) }
    catch (reason) { return 0 }
}
let values = await Promise.all([lookup(7), lookup(9)])
values.reduce((sum, n) => sum + n, 0)
```

`try` handles thrown values, script type errors and **awaited** rejections. Returning a promise without awaiting it passes failure to the caller. Use `throw reason` to rethrow. Bad host replies, cancellation, hard limits and preflight failures cannot be caught. Revoke a tool in the host by stopping the run, not by sending a catchable tool error.

`" 甲,乙 ".trim().split(",").join(" / ")` returns `"甲 / 乙"`. Trim removes Unicode whitespace. Split retains empty fields; an empty separator yields Unicode scalars, not bytes. Join accepts only strings. `"abab".replace("ab", "x")` gives `"xx"`: every non-overlapping literal match is replaced, and an empty search string raises a type error.

### Promise API

CodeMode adds JavaScript-style Promise methods to its script language. It does not run JavaScript. Scripts using structured data, extended expressions, functions, `try`, `Promise` calls, `await`, arrow functions, or chain methods use Promise mode throughout, including calls before the first `await`. The final expression is automatically awaited. Arrays, text, numbers, and settlement records can be returned as JSON. Undefined results become `null`.

| API | Behavior |
| --- | --- |
| `new Promise((resolve, reject) => { resolve(42) })` | Runs the executor immediately. The first resolution, rejection, or thrown value wins. Returning a value does not settle the promise. |
| `Promise.withResolvers()` | Returns `promise`, `resolve`, and `reject`. Use fields or `let {promise, resolve, reject} = Promise.withResolvers()`. |
| `Promise.resolve(value)`, `Promise.reject(reason)` | Adopt a promise or fulfill with a value; reject with a reason. Both arguments are optional. |
| `Promise.try(fn, arg1, arg2)` | Calls the function now with zero or more arguments. Adopts its result or rejects if it throws. |
| `p.then(onValue, onError)`, `p.catch(onError)` | Return a new promise. Missing or non-callable handlers pass through the original outcome. A handler can return a value or promise, or `throw` a reason. |
| `p.finally(cleanup)` | Waits for cleanup and preserves the outcome unless cleanup throws or rejects. |
| `Promise.all(items)` | Returns values in input order or rejects on the first rejection. |
| `Promise.allSettled(items)` | Waits for all outcomes. Each record has `status` and either `value` or `reason`. |
| `Promise.race(items)` | Uses the first fulfillment **or** rejection. An empty race stays pending. |
| `Promise.any(items)` | Uses the first fulfillment. If none succeed, rejects with an `AggregateError` whose `errors` are in input order. |

The four group methods accept arrays, tool lists, or strings (one item per Unicode scalar). Plain values count as fulfilled. With empty input, `all` and `allSettled` produce `[]` and `any` rejects with an empty error list. A non-iterable input, including a scalar JSON number, rejects the group promise with `"TypeError"`. A losing promise is still usable if the script awaits it later.

Callbacks use `x => x + 1` or `async x => { return await Tools.lookup(x) }`. Use `return` in block bodies. Use `await` at the top level or inside an `async` callback. Access results with `items[0]`, `items.length`, or `items.map((item, i) => ...)`. There are no custom JavaScript objects, thenables, subclasses, or timers.

Ready callbacks run in first-in, first-out order before a worker pauses. Blood's `std.VecDeque` holds those jobs. Scoped `std.tasks` operations join their children before leaving the scope; they cannot transfer a live wait to another worker. CodeMode saves the pending work as data instead.

### Failures

The CLI reports `failed` with a `code` and an `at` byte offset (`0` when not applicable).

- `syntax`, `unknown_tool`, or a statically known `argument_type` error: validation failed before dispatch, even inside an unused callback. Preflight checks known fields and elements of literal arguments. It distinguishes a missing object field from an operation that throws. For example, `{}.length` is `undefined`, but `null.length` raises a catchable `TypeError`. It rejects resolver handles, including those nested in JSON payloads or read from known `Promise.allSettled` rejection reasons. A field named `resolve` can still hold ordinary JSON data. If a callback result or a computed index determines the argument type, the worker checks the argument before issuing that call.
- `stale_reply`: the ID does not match a pending call, or the run has ended. A mismatched ID leaves the pending call intact.
- In Promise mode, `error: true` rejects that tool promise with `"tool_error"`. Use `.catch` or `allSettled` to handle it. A rejection without an observer when the ready queue drains ends the run with `tool_error`, `aggregate_error`, or `unhandled_rejection`.
- `reply_type`, `cancelled`, `overflow`, a synchronous `tool_error`, or an exhausted run budget: the run has ended. Do not send another reply.
- `snapshot`: the snapshot is damaged or incompatible. `message`: the worker could not accept the protocol message.

### Limits

| Resource | Maximum | Failure code |
| --- | ---: | --- |
| Source / nesting | 4,096 UTF-8 bytes / 32 levels | `source_limit` / `depth_limit` |
| Input line, excluding LF | 65,536 bytes | `message_limit` |
| String / list or tool table | 1,024 UTF-8 bytes / 64 items | `string_limit` / `collection_limit` |
| Snapshot, including header | 16,384 bytes | `snapshot_limit` |
| Steps (including Promise jobs) / tool requests | 10,000 / 64 | `step_limit` / `call_limit` |
| Managed bytes | 65,536 | `memory_limit` |
| Output | 20 bytes for a decimal answer; 16,384 JSON bytes in Promise mode | `output_limit` |

Lower `steps`, `calls`, `bytes`, or `output` at start with [`codemode.Limits`](../pkg/codemode/limits.blood) or the CLI's `limits` object. The default `output` budget is 16,384 bytes. For synchronous scripts, the runtime caps it at the 20 bytes needed for the largest integer. Values above the configured maxima fail with `limits`. Restoring a snapshot does not reset the counters.

Managed bytes measure work, not process memory. Synchronous slots, values, and list entries cost eight bytes plus UTF-8 payloads. Promise runs also charge for bindings, captured variables, promises, and queued work. Discarding a value does not refund its cost. A large batch can hit the snapshot limit before the tool count limit.

The [example host](../examples/host/worker.blood) enforces one five-second deadline across tool waits and worker restarts. Each worker gets two CPU seconds, 256 MiB of address space, 32 file descriptors, and no core dumps. These limits do not isolate tenants.

## Run the CLI on WASI

Blood builds the **interpreter** for WASI Preview 1, not the model's program. This artifact includes neither the Linux example host nor the [bd guest bridge](#guest-abi-v1). With `wasm-ld` and Node.js 26.15.1, run the parity test from the project root:

```sh
blood pkg fetch
blood build cli.main -o bin/codemode-worker
blood build cli.main --target wasm32-wasip1 -o bin/codemode-worker.wasm
node scripts/wasi-smoke.mjs ./bin/codemode-worker bin/codemode-worker.wasm
```

Deploy `bin/codemode-worker.wasm` with stdin and stdout connected to the same private JSON Lines channel. Give each run or session its own instance and allow only `fd_read`, `fd_write` and `proc_exit` from `wasi_snapshot_preview1`. Do not provide directories, environment variables, sockets or threads. The [test runner](../scripts/wasi-smoke.mjs) caps linear memory at 1,024 pages (64 MiB) in the in-memory module before instantiation. A parent process kills each worker after 10 seconds. These are host controls, not guarantees provided by the artifact. Set equivalent limits in your runtime and separately limit the host process. Node's experimental WASI API alone is not a security boundary.

CI runs the same transcripts on native and WASI workers, including restoring plain and compressed waits, partial Promise batches and sessions in fresh instances in both directions. Interchange requires the same build, source, ordered signatures and snapshot format. Do not assume compatibility across builds.
