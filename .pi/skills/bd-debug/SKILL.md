---
name: bd-debug
description: Use the bd_debug tool to reproduce or verify bd terminal UI behavior, including slash commands, keyboard input, cursor movement, resizing, scrolling, cancellation and mock replies. Also use when explaining, fixing or extending bd_debug. Skip noninteractive CLI checks and live provider tests.
---

# Debug the bd terminal in Pi

`bd-debug` is the Pi skill; `bd_debug` is one tool with seven actions.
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
   The first line shows `columns x rows`, the OSC 7501 state and the 1-based cursor `column,row` or `hidden`.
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
| `start` | Open a fresh terminal and return its first screen. |
| `screen` | Read the current screen without sending input. |
| `send` | Type `text` first, then press `keys` in order. Include `Enter` to submit. |
| `resize` | Set both `cols` (1–240) and `rows` (1–100) after `start`. |
| `reply` | Supply assistant `text` for a pending mock request. This cannot simulate a tool call. |
| `log` | Read up to 20 recent debug events (32 KiB maximum). |
| `stop` | Close the terminal and discard its temporary files. |

For actions that return a screen, use `waitFor` to wait up to three seconds for a substring.
If it times out, inspect the returned screen before repeating an action that could submit input twice.

## Example: narrow help and a mock reply

Each line is a separate `bd_debug` call, not a shell command.

```jsonl
{"action":"start"}
{"action":"send","text":"/help","keys":["Enter"],"waitFor":"bd help"}
{"action":"resize","cols":42,"rows":12}
{"action":"screen","waitFor":"Esc back"}
{"action":"send","keys":["Esc"]}
{"action":"send","text":"你好 👩‍💻 test","keys":["Enter"],"waitFor":"working"}
{"action":"reply","text":"**收到**","waitFor":"收到"}
{"action":"log"}
{"action":"send","text":"/new","keys":["Enter"]}
{"action":"resize","cols":80,"rows":12}
{"action":"send","text":"/resume","keys":["Enter"],"waitFor":"Type to filter"}
{"action":"send","keys":["Tab"],"waitFor":"→ 你好 👩‍💻 test"}
{"action":"stop"}
```

Check that `↑↓ scroll` and `Esc back` fit on the same footer row at `42x12`.
After `reply`, check for `done`, the rendered text `收到` and a `model.finish` event in the log.
In the 80-column `/resume` screen, check that `test`, `project` and the timestamp follow the joined emoji on the same row.
To test cancellation instead, send `{"action":"send","keys":["Esc"],"waitFor":"Stopped"}` while `working`, then stop.
