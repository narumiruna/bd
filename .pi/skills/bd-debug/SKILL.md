---
name: bd-debug
description: Use the bd_debug tool to reproduce or verify bd terminal UI behavior, including slash commands, keyboard input, cursor movement, resizing, scrolling, cancellation and mock replies. Also use when explaining, fixing or extending bd_debug. Skip noninteractive CLI checks and live provider tests.
---

# Debug the bd terminal in Pi

`bd-debug` is the Pi skill; `bd_debug` is the tool.
For example, enter `/skill:bd-debug Check that /help still shows both footer hints at 42×12` in Pi.
For a usage question, explain the relevant actions without starting a terminal.

## Run a check

1. If `bd_debug` is missing, ask the user to run `/reload` in Pi from the trusted repository root.
   For Linux prerequisites, see `docs/development.md` under “Debug the bd terminal from Pi”.
2. If `bin/bd` is missing or bd has changed, run `bash scripts/build-bd.sh` from the repository root.
   Stop any old test terminal before starting the rebuilt binary.
3. Call `bd_debug` with `start`, then run one action at a time in the same terminal.
   The real binary runs offline with an empty project, a temporary home and a dummy login, not in the user's existing session.
   Never enter secrets: Pi can send tool inputs and results to its provider.
4. Check the returned text against the requested behavior.
   The first line of a screen shows `columns x rows`, the OSC 7501 state and the 1-based cursor `column,row` or `hidden`.
   If a check fails, capture the screen and relevant log events before cleanup.
5. Always call `stop` when finished, even after a failed check.
   Report the steps, terminal size and observed result, including what you could not verify.

## Maintain bd_debug as you use it

If you encounter a `bd_debug` bug or need a missing capability for the current task, fix the tool and update this skill in the same change without waiting for a separate request.
Respect explicit read-only instructions.

1. Reproduce the problem with the shortest sequence of actions, or identify the operation the tool cannot express.
   Distinguish a tool issue from a bug in `bd` itself, a stale binary or a missing prerequisite.
   Do not change the debugger to hide a `bd` failure.
2. Make the smallest necessary change to `.pi/extensions/bd-debug.ts` and, for terminal behavior, `scripts/bd-debug.py`.
   Preserve offline isolation, dummy credentials and cleanup.
3. Update `.pi/skills/bd-debug/SKILL.md` with the corrected usage or new capability and a verified example.
   Keep `docs/development.md` and the Changenote in sync with user-facing changes.
4. Add a regression case to `scripts/bd-debug-smoke.js` and run `pi -ne -e ./scripts/bd-debug-smoke.js --offline --no-session -p /bd-debug-smoke` from the repository root.
   Follow the repository checks in `AGENTS.md`.
5. Repeat the original check in a fresh Pi session or after `/reload` so the updated extension is active.
   Report what changed and which checks passed or remain unverified.

## Actions

| `action` | Usage |
|---|---|
| `start` | Open a fresh terminal and set the first screen as the baseline. Optional `cols` and `rows` default to 110 and 24. |
| `screen` | Read the current screen without sending input. |
| `send` | Type `text` first, then press `keys` in order. Include `Enter` to submit. |
| `resize` | Set both `cols` (1–240) and `rows` (1–100) after `start`. If the size changes, the tool waits for bd to redraw before it checks `waitFor`. |
| `reply` | Supply assistant `text` or set `outcome` to `http429` or `http500` without text. This cannot simulate a tool call. |
| `baseline` | Save the current screen in memory as the new reference and return it. |
| `diff` | Return JSON with changed rows, size, cursor, status and pending reply count since the baseline. The baseline stays fixed. |
| `log` | Read up to 20 recent debug events (32 KiB maximum). |
| `stop` | Close the terminal and discard its temporary files. |

## Wait for a result

Use `waitFor` on screen actions and `diff` to wait up to three seconds.
A string matches anywhere, including the header and your prompt.
For example, if a prompt contains “done”, use `{"status":"done"}` instead of the string `"done"`.
All fields in an object must match at the same time.

- `contains` and `absent` search only the visible rows.
- `status` matches the OSC state exactly: `idle`, `working`, `done`, `error` or `blocked:kind=auth`.
- `cursor` is `"hidden"` or a 1-based position such as `{"col":3,"row":11}`.
- `pendingReplies` counts mock requests that `reply` can answer.
  Wait for `{"pendingReplies":1}` before a normal reply. If two requests are pending, `reply` answers the foreground request first.
  To check cancellation during `/compact`, send `/new` with `Enter` and wait for `{"status":"idle","pendingReplies":0}`.
  During retry backoff, `status` can be `working` with no pending request.
- `stableMs` (1–2999) requires the same visible text, size, cursor, status and pending count for that many milliseconds.
  A running timer can change the text.

If a wait times out, inspect the last screen before repeating an action that could submit input twice.
A failed `baseline` wait keeps the previous reference.
In `diff.changes`, rows start at 1, `null` means a row did not exist and `""` means a blank row.
If `truncated` is true, the result omits some changes.
Neither `diff` nor `stableMs` checks colors or other styling.

## Example: narrow help and a mock reply

Each line is a separate `bd_debug` call, not a shell command.

```jsonl
{"action":"start","cols":42,"rows":12}
{"action":"send","text":"/help","keys":["Enter"],"waitFor":{"contains":"bd help","cursor":"hidden"}}
{"action":"diff","waitFor":{"contains":"Esc back","stableMs":80}}
{"action":"send","keys":["Esc"],"waitFor":{"absent":"bd help"}}
{"action":"baseline"}
{"action":"send","text":"你好 👩‍💻 test","keys":["Enter"],"waitFor":{"status":"working","pendingReplies":1}}
{"action":"reply","text":"**收到**","waitFor":{"status":"done","contains":"收到","pendingReplies":0}}
{"action":"diff"}
{"action":"log"}
{"action":"send","text":"/new","keys":["Enter"]}
{"action":"resize","cols":80,"rows":12}
{"action":"send","text":"/resume","keys":["Enter"],"waitFor":"Type to filter"}
{"action":"send","keys":["Tab"],"waitFor":"→ 你好 👩‍💻 test"}
{"action":"stop"}
```

Check that `↑↓ scroll` and `Esc back` fit on the same footer row at `42x12`.
After `reply`, check that `diff` shows the change from `idle` to `done` and the rendered text `收到`.
Check for a `model.finish` event in the log.
In the 80-column `/resume` screen, check that `test`, `project` and the timestamp follow the joined emoji on the same row.
To test cancellation instead, send `{"action":"send","keys":["Esc"],"waitFor":{"status":"idle","contains":"Stopped"}}` while `working`, then stop.
For an offline retry example, see “Debug the bd terminal from Pi” in `docs/development.md`.
