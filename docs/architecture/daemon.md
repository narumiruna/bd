# bd daemon architecture

**Status: Partially implemented.** The shared daemon is the default for interactive chats. This document also describes proposed behavior. See the [current bd guide](../bd.md#manage-the-local-daemon) for supported commands and the standalone option.

## System context

One local daemon manages all conversations for an OS user and a verified `~/.bd` directory. The CLI and TUI are clients of the same daemon. Closing a terminal disconnects a client without cancelling its work. Restarting the daemon is different: it can restore history, not running programs.

An **Agent** has an identity and a place in the Agent Tree. A **Session** holds one conversation. Starting a new Session for a child keeps the same Agent. Starting fresh at the root creates a separate Agent Tree. There is no global primary Agent or separate Team entity.

```mermaid
flowchart TD
    D[bd daemon] --> A[root · Agent A]
    D --> B[root · Agent B]
    A -->|spawn| C[reviewer · Agent C]
    A -->|spawn| E[tester · Agent E]
    C -->|spawn| F[researcher · Agent F]
    A -->|current| S1[Session 1]
    C -->|current| S2[Session 2]
    X[Client 1] -.->|view| S1
    Y[Client 2] -.->|view| S2
```

Here `@root` from C or F addresses A, never B. Client 2 can inspect another Session without changing Client 1's view. If A is idle while C is working, closing both clients does not stop C.

## Domain model

| Concept | Meaning |
| --- | --- |
| Agent | Identity, name, role, tool permissions and position in the Agent Tree. An open Agent has one current Session at a time and can have earlier saved Sessions. |
| Session | One conversation with its own ID, history, branches, model settings and input queue. It is the unit of storage, subscription and loading. |
| Run | One execution of the agent loop, from accepting work until completion, failure or interruption. An Agent runs at most one Run at a time. |
| Turn | One assistant response and the tool calls and results it produces. If another model request is needed, a new Turn starts within the Run. |
| Client | An independent view of the daemon. Selecting a Session in one client does not grant control or change another client's selection. |

For example, a prompt to fix a test can start one Run with three Turns: read the failing test, edit the implementation, then report the result. Interrupting the Run stops further Turns, not the Session or the Agent.

### Two different trees

- **Agent Tree:** Who spawned whom. An Agent is the root when `agent_id == root_agent_id` and it has no parent. A child records its immediate `parent_agent_id` and inherits its parent's `root_agent_id`. Display the reserved name `root`, use the path `/root` and address it with `@root`. Being root does not grant write access.
- **Session Tree:** How entries in one conversation branch. Each branch follows a path through the history. The selected position determines the active branch. `/tree` navigates this history, never the Agent hierarchy.

Spawn creates an Agent and its first Session. Fork copies committed history into a new Session and records `forked_from_session_id` as provenance. It does not establish Agent parentage. A branch change keeps both IDs.

### Identity and lifetime

| Identifier | Scope and use |
| --- | --- |
| `agent_id` | Stable identity unique across the daemon's Agent Trees, independent of the current Session, runtime and display name. |
| `root_agent_id`, `parent_agent_id` | Tree membership and immediate parent. Neither changes when a child starts or resumes a Session. |
| `session_id` | Stable conversation ID. Keep existing saved IDs. Reserve a UUIDv7 for a new Session before its first save. |
| `runtime_id` | New on each activation of a Session. Reject late jobs and commands from previous activations, even after switching back. |
| `run_id` | New for each execution. Steering and interrupts target the intended Run. |
| `turn_id` | Identifies a single model response and its tool operations within a Run. |
| `event_seq` | Increasing sequence for one `runtime_id`. Not a journal offset or a cross-restart cursor. |
| `control_epoch` | Unique for each grant of control over one Agent Tree. Releasing control invalidates the grant. |
| `command_id` | `(runtime_id, control_epoch, counter)` for a mutation of a loaded Session. Independent of the JSON-RPC request ID. |

Resolve names and paths to Agent IDs before dispatch. Never route by tab index, a fixed numeric ID or a separate root flag. Treat the numeric handles used by [current agent tools](../../pkg/coding-agent/core/agents.blood) as local to the live tree. Do not reuse a retired handle or interpret a historical sender handle as a current recipient.

## Components and boundaries

```mermaid
flowchart TD
    TUI[Terminal UI] --> Client[Client adapter]
    CLI[CLI commands] --> Client
    Client <-->|JSON-RPC over Unix socket| IO
    subgraph D[bd daemon]
        IO[IPC reactor] --> M[Agent Registry]
        M --> R[Session Runtime 1]
        M --> S[Session Runtime 2]
        R --> W[Bounded model and tool workers]
        S --> W
        W -->|Tagged results| M
        R --> Store[Session Store]
        S --> Store
        Store -->|Commit results| M
        R -->|Ordered events| IO
        S -->|Ordered events| IO
    end
    Store --> Disk[(JSONL journals and lineage)]
```

| Component | Owns | Must not do |
| --- | --- | --- |
| Client | Selected Agent and Session, tabs, menus, drafts, scroll position, rendering, browser, recording and external editor | Run the model loop or write journals. |
| IPC reactor | Peer validation, framing, routing and one bounded output queue per connection | Wait for disk sync, a worker, a tool or a slow reader. |
| Agent Registry | Agent Tree, current Session per Agent, load reservations, runtime lookup, project context, control and peer routing | Hold registry locks during I/O or use the root's model loop to schedule children. |
| Session Runtime | One ordered mailbox, history, model, queue, current Run and Turn, pending decisions and event order | Mutate another Session's state or depend on a terminal. |
| Workers | Immutable model and tool jobs tagged with Agent, Session, runtime, Run, Turn and operation IDs | Update a conversation directly. The owner validates each result before applying it. |
| Session Store | Ordered writes per journal, Agent metadata, Session ownership, branch reads and recovery guards | Acknowledge a commit before storage confirms it. |

One serialized owner per loaded Session allows different Agents to work in parallel. The registry orders changes that affect multiple owners, including spawn, Session replacement and control transfer. A pending commit holds dependent work, not unrelated Sessions or interrupts. Bound loads, workers, mailboxes, pending inputs and output bytes. Reserve capacity for control and cancellation.

### Proposed code layout

Today the interactive [App and Chat](../../pkg/coding-agent/modes/interactive/app.blood) own the conversations and [interactive runtime](../../pkg/coding-agent/modes/interactive/runtime.blood) drives execution. Move that execution behind a headless interface. Keep the [existing package boundaries](../development.md) except for one new protocol package.

| Path | Responsibility |
| --- | --- |
| [`cmd/bd/`](../../cmd/bd/) | Client and server entry points, auto-start, socket, lock and signals. |
| `pkg/protocol/` (new) | Request, response, event and error types. No terminal, filesystem or execution dependencies. |
| `pkg/coding-agent/server/` (new) | Connections, subscriptions, control and request routing. |
| `pkg/coding-agent/runtime/` (new) | Agent Registry, headless Session Runtime, project context and commit ordering. |
| `pkg/coding-agent/client/` (new) | RPC, reconnect and client views shared by CLI and TUI. |
| [`pkg/coding-agent/modes/interactive/`](../../pkg/coding-agent/modes/interactive/) | Terminal input, local state and display. |
| [`pkg/coding-agent/core/`](../../pkg/coding-agent/core/), [`pkg/agent/`](../../pkg/agent/) | Reuse tools, storage, replay, model transitions and queue semantics. Do not implement a second agent loop in the server. |

Directories inside `coding_agent` share a namespace. Their separation is a convention, not a compiler boundary. Keep runtime interfaces free of TUI types. Declare `jsonrpc` directly where used; it is already [locked through MCP](../../pkg/mcp/package.blood). Grant socket capabilities only where required, including the relevant dependency edges.

## User interface

The table describes the target behavior. `ID` means a Session ID, including a saved ID from an earlier version of bd.

| Action | Result |
| --- | --- |
| `bd` | Start the daemon if necessary. Create a root Agent and an empty Session in the calling project. |
| `bd --no-daemon` | Run the standalone terminal without starting or contacting the daemon. Do not open daemon-managed journals. |
| `bd ls` | Group Agents and their current and saved Sessions by root. Show IDs, project, activity, subscribers, storage health and recovery warnings. Do not activate Sessions or start project tools. |
| `bd -r ID`, `/resume` | Attach to or restore the selected Session. Show its Agent, actual execution directory and whether this is a live connection or restored history. |
| `bd watch ID` | Observe without control. For an inactive Session, read saved history without changing the Agent's current Session. |
| `bd -p TEXT`, `bd -r ID -p TEXT` | Connect first. Submit a separate `run/start` only with control, a compatible context and an idle target. Otherwise fail without sending the prompt. Never reinterpret it as steering. |
| `/new` on a root | Create an independent root Agent with an empty Session. |
| `/new` on a child | Start an empty Session for the same child Agent. Do not spawn another Agent. |
| `/agent new NAME`, `agent_spawn` | Spawn a new child Agent with its own Session. Preserve the [different permissions for user-created and tool-created agents](../bd.md#work-with-multiple-agents). |
| `/agent use NAME` | Select that Agent's current Session in this client only. |
| `@root MESSAGE` | Address the root Agent of the selected tree without changing selection. |
| `/tree` | Change the active branch within the same Session. |
| `/fork` | Keep the selected Agent. Copy the [path before the selected prompt](../bd.md#branch-a-conversation) into a new Session and put the prompt in the editor without sending it. |
| `bd --fork ID` | Create an independent root Agent with a new Session containing all committed branches of the source Session. |
| `/control` | Show, claim or release control. Do not displace a connected controller. |
| Esc, `/agent stop NAME` | After local menus close, interrupt only the targeted Run. Preserve the user stop that prevents automatic peer wake-ups. |
| `/detach` | Disconnect even while busy. Show remaining work, possible charges, unsent-draft warnings and a reconnect command. |
| `/exit`, Ctrl+D | Keep the [idle and draft checks](../bd.md#full-screen-terminal), then detach. Unexpected EOF only detaches. |
| `/recover`, `bd recover ROOT_AGENT_ID` | Inspect a live storage failure, or review a leftover recovery guard without starting project tools. |
| `bd daemon start`, `status`, `stop`, `restart` | Manage the daemon. Start is idempotent. Status and stop never start a server. Stop and restart refuse unsafe shutdown. |

## Key flows

### Start a fresh Session

| Selected Agent | Before `/new` | After `/new` in this client | What happens to the original |
| --- | --- | --- | --- |
| Root | A with Session 1 | New root D with Session 3 | A keeps Session 1, its descendants and its work. Their `@root` still targets A. |
| Child | Reviewer C with Session 2 | Same reviewer C with Session 4 | Session 2 remains available if saved. C keeps its name, role, permission limits, parent, root, descendants and user-stop state. |

On a root, use `session/start` to create a separate Agent Tree. The new root inherits no history, descendants, pending work or approvals. Only the requesting client switches after successful creation.

### Switch Sessions on the same Agent

A child's `/new` (`session/new`) and interactive `/fork` (`session/fork`) replace the Agent's current Session. Unlike `/new`, `/fork` keeps the same Agent even at the root. The Agent keeps its ID, name, role, permission limits, parent, root, descendants and user-stop state. The original Session remains available through `/resume`. Neither form of fork copies pending work or approvals.

Switching the current Session changes the Agent's message destination for all clients. Require control and match the expected Agent, Session, runtime and history revision. Serialize the switch with peer delivery. Refuse it while a Run, decision, queued input, delivery or commit is pending. Persist the new binding before publishing it. On failure keep the original binding and report the error.

Publish `agent/changed` with the old and new Session IDs before retiring the old runtime. Only the requester selects the new Session. Other clients can still inspect saved history and retain their drafts under the original Session ID. Never redirect old drafts, messages, commands or approvals to the new Session. New peer messages addressed to the same Agent use its new binding.

### Load and resume

1. Reserve `session_id` before loading its history. Share a concurrent load but validate each caller's context. Serialize activation per Agent and first context creation per root. A resume during unload waits for teardown or receives `closing`. Release reservations on failure.
2. If the requested Session is already current and loaded, attach without replacing its runtime. To resume an earlier Session on the same Agent, use the same control, idle and binding checks as for a child's `/new`. Reading history alone never changes the current Session.
3. For a cold load, validate the owning Agent, parent chain and permission limits. Use the existing project context for a live tree or establish a fresh one from the caller if none survives. Activate only the requested Session. Never promote a child to root or start siblings to reconstruct the tree.
4. Return an ordered snapshot and register the subscription. History alone cannot restart an interrupted Run, approve work or wake an Agent. Reject a stale picker choice if the target, revision, activity or pending delivery changed.

### Control, messages and decisions

The proposed v1 rule is **one controller per root, multiple observers, subscriptions per Session**. The control grant covers the Agent Tree because a client can address several Agents and change shared settings. It does not require loading every Session. Separate roots can have different controllers.

- The first eligible interactive client gets free control. Other clients observe. `bd watch` never claims control. Only the controller can change settings, submit user work, manage Agents or answer decisions. Check tool permissions independently; controlling a read-only child does not make it a writer.
- Release control explicitly, on disconnect, on the last unsubscribe from the tree or after a heartbeat timeout. Invalidate the old epoch before another grant. Observers must claim free control explicitly. Already admitted work continues; late commands from the previous controller fail.
- Resolve peer messages within the sender's tree. Pin both recipient Agent and current Session before enqueueing. A live tree may reload an eligible idle recipient on demand. Respect explicit stops and closed recipients. Do not send to a replacement with the same name. Preserve [steering and follow-up order](../bd.md#pending-messages-and-drafts). An agent message is not user authorization.
- A human decision has a `decision_id`, target Session, Run and operation, reason and allowed actions. Accept one response only while the grant, request and policy still match. Disconnect grants nothing. Restart requests tied to a vanished client resource, such as a login callback. Keep login data out of observer events.

Closing a child retires the Agent from live routing, not its saved history. Close only an idle child without outstanding work or live descendants. Notify subscribers, offer its root and keep drafts local to the original Session. Unsubmitted edits do not survive a client crash.

### Reconnect without gaps

Use `session/resume(session_id)` for an explicit selection. After transport loss reconnect to the **exact** `(session_id, runtime_id)` instead. If the runtime is gone, report `runtime_gone`. An Agent may have switched Sessions before its reply arrived. Check the Agent's current binding and command receipts. Do not silently reactivate the previous Session or send input to the replacement.

```mermaid
sequenceDiagram
    participant C as Client
    participant R as Session Runtime
    participant W as Worker
    C->>R: session/reconnect(session_id, runtime_id)
    R->>R: Capture view at S and register subscriber in one step
    W-->>R: Progress
    R->>R: Queue event S+1 behind snapshot
    R-->>C: Snapshot(runtime_id, S, cursor, live state)
    R-->>C: Event S+1
    C->>R: session/read(cursor)
    R-->>C: History page at the pinned revision
```

The snapshot includes Agent identity and lineage, current Session binding, role, execution directory, control, queue, active Run and Turn, partial output, open decisions and storage health. Capture an immutable view, not a copy of the journal. Page history by revision and stable item ID. Return `stale_cursor` if that view is gone. A late page cannot replace newer live state.

Each subscription receives the complete sequence for its runtime, including relevant control and binding changes. Private responses are not sequence entries. Discard duplicates and resnapshot on gaps. Discard the old projection on runtime change. Disconnect a slow client rather than stall a worker, drop arbitrary events or retain an unlimited event log. Reconnect restores current state, not every intermediate token.

### Submit a Run and handle lost replies

1. Validate the controller, epoch and exact runtime. Check the command counter and payload fingerprint **before** mutable preconditions. An identical retry returns the previous receipt or `pending`, even if the first submission already made the Agent busy. Reject conflicting payloads.
2. Require contiguous counters starting at 1 per runtime and grant. Reserve the next counter before checking permissions, expected binding, revision, activity and target Run. Cache rejections that consumed a counter. Keep a high-water mark when old receipts expire.
3. Commit a user message or queued input before acknowledging `accepted` or calling a provider. Acceptance does not mean completion. A Turn can finish while the Run still has more work. An interrupt acknowledges admission; a subsequent event reports the Run's outcome.
4. After a lost response, query `command/status` with the original ID. A new controller can inspect receipts but cannot reuse an old grant. A retired counter with no receipt returns `outcome_unknown` and cannot execute. Reconcile history before any deliberate new submission.

This guarantees at-most-once admission within a live command scope, not exactly-once external execution. Creation never includes an implicit prompt. If creation, a Session switch or a fork has an uncertain outcome, check the Session list, bindings and available receipts. Never repeat the operation automatically.

## Data ownership and recovery

### Project and account boundaries

The Agent Registry retains one `ExecutionContext` per live root until the last dependent runtime and job have drained. It is not owned by the root Agent's model loop. A child can keep working after the root's Session unloads.

- Pin the project by open directory and file identity. Compare it with the initiating client's directory identity. Use handle-relative access or [pinned paths](../../pkg/coding-agent/core/pinned_paths.blood) for filesystem operations and subprocess `cwd`. Fail if identity cannot be preserved. A display path is not an execution handle.
- Capture the initiating client's tool environment in memory. Never change the daemon's process-wide directory or environment. Set `cwd` and environment explicitly for Bash, Git and local MCP processes. Pass only configured entries to MCP servers. Preserve restricted provider environments. Reject invalid contexts rather than inheriting daemon defaults.
- Bind trust, skills, MCP, CodeMode and tool policy to the project context. A warm attach cannot change them. Reject conflicting flags. Require confirmation before taking control from a different project. When establishing a new tree context, use the caller's project, not the journal's historical directory label. If the label differs or is missing, require confirmation before activation. Do not send `-p` when confirmation is required.
- Share login storage and saved defaults, not mutable project settings or live MCP connections between roots. Coordinate account changes across affected Sessions. Revalidate identity, project, trust and settings before affected work. `/reload` does not import another client's environment. Keep environment snapshots, credentials and private RPC payloads out of logs, journals and snapshots. Tool output remains subject to the [plaintext journal warning](../bd.md#settings-and-saved-conversations).

### Session Store

Keep `~/.bd/sessions/<session_id>.jsonl` and the existing [journal](../../pkg/coding-agent/core/journal.blood), [branch](../../pkg/coding-agent/core/branches.blood) and [replay](../../pkg/coding-agent/core/replay.blood) semantics. Do not rename files or regenerate Session IDs. Open a legacy journal without Agent metadata under a standalone root. Never infer parentage from historical sender names, numeric IDs or the working directory.

Keep Agent relationships outside conversation history. The proposal uses an atomic private metadata file per root. Record Agent IDs, parent links, names, role limits, closed state, Session ownership and the current Session ID per Agent. Track fork provenance separately. A new journal references its owning Agent's metadata in its first record. A fork must write its own binding, not copy the source binding. A missing referenced file is an error, not evidence of a legacy root.

Persist ancestor identities before a child becomes durable. A new empty Session needs no fabricated prompt. Keep its binding in metadata when necessary so a child that ran `/new` cannot silently revert to its previous conversation after unload. Validate unique ownership, parent chains and absence of cycles. Conflicting or incomplete metadata requires review. Apply the stricter of stored role limits and current policy.

- Serialize writes per file. Check directory, owner, file identity, length and the 64 MiB journal limit. Stage updates separately. Write complete records, sync the file and sync the parent directory when publishing a file. Only then advance committed state. Apply the same rules to branch selection, Agent metadata, Session switches and forks.
- Commit a tool call before dispatch and its result before dependent work or final success. Previews are provisional. For a group, commit calls before dispatch and preserve result order. Never repeat an external action to reconstruct missing output.
- Validate and reserve all recipients before a multi-Agent submission. Dispatch only after all required input commits succeed. On partial persistence, hold affected work for review. Do not claim cross-file atomicity. Undelivered peer messages are live state, not a durable delivery guarantee.
- On write, sync, size or identity failure, report `storage_error`. Block dependent work and mutations of affected Sessions. A shared lineage failure blocks the tree. Request cancellation where possible, collect in-flight results and retain unsaved state. Allow inspection and interruption. Notify clients and show the failure in `bd ls`. Do not evict or report a clean shutdown.
- Under lock verify the file and committed prefix. Retry only if the tail is unchanged, or sync without appending if it exactly matches the staged bytes. Never overwrite an ambiguous tail. Offer a private export. Abandoning unsaved memory requires confirmation and does not certify a clean journal.

### Unclean exit

A valid JSON line does not prove a failed sync succeeded. A daemon crash does not prove that subprocesses stopped.

1. Before the first write or external work, durably publish `~/.bd/recovery/<root_agent_id>.json` with project identity and affected Agent and Session IDs. Add each affected ID before use. Use [atomic private file writes](../../pkg/coding-agent/core/storage.blood). Refuse work if the guard cannot be persisted. Remove it only after clean writes, worker drain and managed child cleanup, never simply because the root unloaded.
2. On startup, scan leftover guards under the daemon lock before admitting work. An ownerless guard, including one left by explicit abandonment, makes the affected history review-only and blocks new execution in that project. An unreadable guard blocks execution until reconciled. Never signal a process based only on a saved PID.
3. `bd recover ROOT_AGENT_ID` shows the affected files and available evidence. Require explicit review of uncertain processes, effects and history. Serialize recovery and reject stale confirmation or a live owner. Validate and sync the history the user keeps. Quarantine ambiguous files without overwriting them. Clear the guard durably only after reconciliation.
4. Mark unfinished calls interrupted with unknown external outcomes. Show undelivered user inputs for review. Never replay a Run, tool or approval automatically. Recovery cannot undo file changes or guarantee preservation of uncommitted memory.

## Lifecycle and deployment

Distinguish **detach** (drop a subscription), **interrupt** (stop a Run), **unload** (release one Session Runtime), **close** (retire a child Agent from routing) and **shutdown** (stop the daemon).

Track residency (`unloaded`, `loading`, `loaded`, `unloading`), activity (`idle`, `running`, `waiting`, `cancelling`), storage health and subscriber count separately. Start a proposed 60-second timer per idle, unsubscribed Session. Recheck the exact runtime and all blockers before unload: queued input, message delivery, decisions, retries, compaction, jobs, unsaved changes and state that cannot be restored safely. Drain workers before removing the live runtime. Unload does not change which Session belongs to the Agent. Keep the shared context and routing records while descendants still need them.

For stop or restart, close admission first. Refuse with blocking IDs and reopen admission if loads, accepted work, decisions or unsafe writes remain. Otherwise notify clients, drain runtimes and managed subprocess groups, close the socket and release the lock last. Restart only after confirmed shutdown. On SIGTERM attempt a bounded drain. If the process is forcibly terminated, use crash recovery on next start.

### Local transport

1. Use the same `bd` binary for client and detached server. Verify the private `~/.bd` directory (`0700`), socket `daemon.sock` (`0600`) and peer UID on both ends. The trust boundary is the OS user. No TCP listener for daemon RPC or embedded fallback.
2. On eligible commands, auto-start without terminal streams. Only the holder of the lifetime `daemon.lock` may bind or remove a verified stale socket after a failed probe. Never unlink a live endpoint, symlink or non-socket. Competing clients retry with bounded backoff. Reject overlong paths explicitly.
3. Require `initialize` before Agent or Session traffic. Negotiate protocol major, minor and capabilities. Report daemon version and instance ID. On incompatibility, do not replace a running daemon or start another writer. Keep status and safe stop available. `bd update` replaces the executable, not the running server.
4. Send newline-terminated JSON-RPC 2.0 objects over a Unix domain socket. Reject batches in v1. Bound both framing and parsing at 16 MiB encoded. Page by bytes, chunk oversized history or previews, reject oversized submissions before admission and close invalid or truncated streams.

### Protocol surface

| Scope | Proposed methods |
| --- | --- |
| Connection and daemon | `initialize`, `ping`, `daemon/status`, `daemon/shutdown` |
| Agent | `agent/list`, `agent/spawn`, `agent/rename`, `agent/close` |
| Session | `session/start`, `session/new`, `session/list`, `session/loaded/list`, `session/read`, `session/inspect`, `session/action`, `session/resume`, `session/reconnect`, `session/unsubscribe`, `session/branch`, `session/fork` |
| Control | `control/claim`, `control/release`, `decision/respond`, `command/status` |
| Execution | `run/start`, `run/steer`, `run/enqueue`, `run/withdraw`, `run/interrupt` |
| Storage recovery | `storage/recheck`, `storage/export`, `storage/abandon`, `recovery/review`, `recovery/resolve` |

The optional `interactive` capability enables `session/inspect` and the reviewed trust, MCP edit and manual compaction variants of `session/action`. A subscribed client can request usage, tool, trust or MCP display data for a specific Session, runtime and revision. The server rejects oversized replies. The client discards a report if the selection, control grant or revision changes. The existing history and direct action methods do not require this capability.

Changes use the existing command ID, receipt and control checks. Project edits also require the idle root writer. The initiating terminal handles private account input and HTTP redirects. Only the resulting MCP credential goes to the daemon in a targeted edit, never in the menu, events or receipts. Manual compaction runs on the Session owner without adding a user message. Local recovery requires a separate confirmation tied to the proposal and control grant.

Notifications include `agent/changed`, `session/changed`, `control/changed`, `run/started`, `turn/started`, `message/delta`, `tool/started`, `tool/completed`, `decision/requested`, `decision/resolved`, `turn/completed`, `run/completed` and `storage/changed`. Only `run/completed` signals the execution's final outcome: success, interruption or failure. Use typed actions for model changes and login, not a generic terminal-command RPC. Lifecycle and ownerless recovery requests are for verified local clients, not model tools.

### Blood dependencies

Use [Blood 0.0.30](https://github.com/anomalyco/blood/releases/tag/v0.0.30) and the official [jsonrpc package](https://github.com/anomalyco/blood/tree/v0.0.30/pkg/jsonrpc) for encoding and validation. Use `std.sys.Unix`, `std.sys.Net`, `std.json.Framer`, `std.sync.IoSlot`, `std.sync.wait_any`, bounded `std.sync.Channel` queues and `std.tasks.PoolTasks`. Channels distribute work; they do not broadcast. Use `std.sys.spawn_io` with `detached`, `IoChild.detach`, `std.sys.Fs.lock` and `std.sys.Signals`. On Linux register signal watchers before creating worker threads.

## Design constraints and verification

One process makes ownership explicit but a crash affects every loaded Session. Keep v1 local. Defer remote access, multiple simultaneous controllers for one root, database migration, automatic daemon replacement and automatic continuation after a crash.

### Acceptance scenarios

These are proposed tests, not results.

| Scenario | Required observation |
| --- | --- |
| Ten clients start; two load the same saved ID | One listener, one load, one owner for that Session. |
| Two clients focus different Sessions in one tree | Local selection and drafts stay independent. Only one controller; another root can have its own controller. |
| One client runs `/new` on root A while another watches A's busy child | Only the requesting client switches to a new root and empty Session. The child continues working and its `@root` still targets A. |
| In A → B → C, run `/new` on read-only C | C has a fresh Session but keeps its Agent ID, parent B, root A, descendants and permission limits. No extra Agent appears. |
| Run `/fork` on a root or child, then send it a peer message | The same Agent receives the message in its new Session. Only the selected history prefix was copied. The original Session remains resumable. |
| A peer delivery races a child's `/new` or an interactive `/fork` | Either delivery reserves the old Session and prevents the switch, or the switch wins and a new delivery resolves the new binding. No silent redirection. |
| A child switches Sessions and the reply is lost | Reconnect checks the binding and receipt. An old observer's draft cannot be sent to the new Session. |
| A Run needs three model responses | Three distinct Turns end within one Run. No premature success or idle unload between Turns. |
| A nested child addresses `@root` after the root's Session unloads | It reaches the original root Agent, not the immediate parent or an unrelated root. The child keeps its project context. |
| A child saves before its root; the daemon later restarts cleanly | The child retains its lineage and permission limit. No fabricated prompt or sibling activation. |
| A child journal references missing or inconsistent metadata | No implicit promotion to root or permission increase. Execution stays blocked. |
| Resume a legacy ID, branch, spawn, then use `bd --fork` | The old Session ID still works. A branch keeps it, a child gets a separate Session and the fork records provenance under a new root. |
| Unload races resume, a stale completion or an interrupt | No duplicate owner. Old operations cannot affect a new runtime or Run. |
| Two projects use different settings; a directory is replaced | Tools use the pinned context or fail. An incompatible `-p` sends nothing. |
| A delta arrives during snapshot creation; another reader stalls | No gap or duplicate in the reconstructed view. Slow subscribers cannot stall workers. |
| A reply is lost after input commit or fork | At most one admission. Missing receipts are uncertain, never an instruction to resend. |
| Disconnect while waiting for a decision | One valid response at most. No implicit approval or eviction. |
| A write is partial, sync fails, or a journal reaches its limit | No false success, dependent dispatch or idle eviction. Preserve ambiguous data for review. |
| A child process survives a crash or a failed write leaves parseable data | The guard blocks automatic execution until reviewed. Never replay external effects. |
| A history item exceeds the RPC limit | Reconstruct it in bounded chunks at a stable revision. |
| Versions differ or stop races a prompt | No embedded fallback, silent replacement or loss of admitted work. |

First verify a headless Run with multiple Turns, a fake provider and no TTY. Then use two clients and a disposable daemon on Linux and macOS, with private homes, offline providers and explicit teardown. Verify the existing [terminal scenarios](../development.md#debug-the-bd-terminal-from-pi) through the client adapter before removing the old execution path.
