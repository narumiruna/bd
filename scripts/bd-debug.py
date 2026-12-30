# /// script
# requires-python = ">=3.11"
# dependencies = ["pyte==0.8.2", "wcwidth==0.9.6"]
# ///
"""One offline bd PTY per Pi tool session. Exchange one JSON line per action."""

import json
import os
import runpy
import select
import sys
import termios
import time
from contextlib import ExitStack
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path

import pyte
from wcwidth import iter_graphemes, wcswidth

smoke = runpy.run_path(str(Path(__file__).with_name("bd-smoke.py")))
REQUEST_PREFIXES = ("", "summary-")


class GraphemeScreen(pyte.Screen):
    def draw(self, data):
        if data.isascii():
            return super().draw(data)
        line = self.buffer[self.cursor.y]
        x = self.cursor.x - 1
        while x > 0 and not line[x].data:
            x -= 1
        if x >= 0 and line[x].data:
            previous = line[x].data
            if next(iter_graphemes(previous + data)) != previous:
                self.cursor.x = x
                data = previous + data
        for cluster in iter_graphemes(data):
            if len(cluster) == 1:
                super().draw(cluster)
                continue
            width = wcswidth(cluster)
            if width <= 0:
                continue
            super().draw(" " * width)
            line = self.buffer[self.cursor.y]
            start = max(0, self.cursor.x - width)
            for i in range(start, self.cursor.x):
                line[i] = line[i]._replace(data=cluster if i == start else "")

    @property
    def display(self):
        return ["".join(self.buffer[y][x].data for x in range(self.columns)) for y in range(self.lines)]


@dataclass(frozen=True)
class Frame:
    dimensions: dict
    status: str
    cursor: dict | None
    pending: int
    text: str

    def render(self):
        position = f"{self.cursor['col']},{self.cursor['row']}" if self.cursor else "hidden"
        size = f"{self.dimensions['cols']}x{self.dimensions['rows']}"
        return f"bd {size} | {self.status} | cursor {position}\n{self.text}"

    def matches(self, expected):
        if not isinstance(expected, dict):
            return not expected or expected in self.render()
        return (
            ("contains" not in expected or expected["contains"] in self.text)
            and ("absent" not in expected or expected["absent"] not in self.text)
            and ("status" not in expected or expected["status"] == self.status)
            and ("cursor" not in expected or expected["cursor"] == (self.cursor or "hidden"))
            and ("pendingReplies" not in expected or expected["pendingReplies"] == self.pending)
        )

    def diff(self, other):
        def change(before, after):
            return None if before == after else {"before": before, "after": after}

        def encode(value):
            return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

        result = {
            "kind": "diff",
            "dimensions": change(self.dimensions, other.dimensions),
            "status": change(self.status, other.status),
            "cursor": change(self.cursor, other.cursor),
            "pendingReplies": change(self.pending, other.pending),
            "changes": [],
            "truncated": False,
        }
        remaining = 50 * 1024 - len(encode(result).encode())
        rows = zip_longest(self.text.split("\n"), other.text.split("\n"))
        for row, (before, after) in enumerate(rows, 1):
            if before == after:
                continue
            entry = {"row": row, "before": before, "after": after}
            remaining -= len(encode(entry).encode()) + bool(result["changes"])
            if remaining < 0:
                result["truncated"] = True
                break
            result["changes"].append(entry)
        return encode(result)


class Display:
    def __init__(self, terminal, waiters):
        self.terminal = terminal
        self.waiters = waiters
        self.baseline = None
        rows, cols = termios.tcgetwinsize(terminal.slave)
        self.screen = GraphemeScreen(cols, rows)
        self.stream = pyte.ByteStream(self.screen)
        self.state = "starting"
        self.partial = b""

    def read(self):
        data = os.read(self.terminal.master, 65536)
        self.stream.feed(data)
        # A PTY read can split a UTF-8 character or an OSC 7501 status report.
        raw = self.partial + data
        consumed = 0
        for match in smoke["STATUS"].finditer(raw):
            consumed = match.end()
            self.state = match[1].decode()
        self.partial = raw[consumed:][-64:]

    def pending_requests(self):
        return [
            prefix for prefix, pipe in self.waiters.items()
            if pipe.read(1) is None and os.path.lexists(self.terminal.root / (prefix + "request"))
        ]

    def snapshot(self):
        screen = self.screen
        cursor = screen.cursor
        return Frame(
            dimensions={"cols": screen.columns, "rows": screen.lines},
            status=self.state,
            cursor=None if cursor.hidden else {"col": cursor.x + 1, "row": cursor.y + 1},
            pending=len(self.pending_requests()),
            text="\n".join(row.rstrip() for row in screen.display),
        )

    def capture(self, action, expected):
        # Wait for a redraw, then drain bursts. A busy bd repaints its timer
        # periodically, so never wait for the entire stream to stop.
        deadline = time.monotonic() + (3 if expected or action == "start" else 1)
        conditions = expected if isinstance(expected, dict) else {}
        stable = conditions.get("stableMs", 0) / 1000
        previous = None
        if action in ("screen", "baseline", "diff"):
            wake = 0
        elif conditions and action in ("send", "reply"):
            wake = time.monotonic() + 0.06
        else:
            wake = deadline
        while True:
            timeout = max(0, min(wake, deadline) - time.monotonic())
            ready = select.select([sys.stdin, self.terminal.master], [], [], timeout)[0]
            if sys.stdin in ready:  # Pi has closed the pipe; requests never overlap.
                raise SystemExit
            if self.terminal.master in ready and time.monotonic() < deadline:
                self.read()
                if not stable:
                    wake = time.monotonic() + 0.06
                    continue
            frame = self.snapshot()
            code = self.terminal.proc.poll()
            if code is not None:
                message = f"bd exited ({code})" + ("\n" + frame.render() if code else "")
                return {"text": message, "exited": True, "error": code != 0}
            now = time.monotonic()
            redrawn = action != "resize" or len(self.screen.dirty) >= self.screen.lines
            if redrawn and frame.matches(expected):
                if previous != frame:
                    previous = frame
                    stable_at = now + stable
                if not stable or stable_at <= min(now, deadline):
                    break
                wake = stable_at
            else:
                previous = None
                wake = deadline
            if now >= deadline:
                if action == "start":
                    self.baseline = frame
                target = f"screen conditions (pending replies: {frame.pending})" if conditions else "screen text"
                return {"text": f"Timed out waiting for {target}.\n" + frame.render(), "error": True}
            if "pendingReplies" in conditions or stable:
                wake = min(wake, now + 0.04)

        if action in ("start", "baseline"):
            self.baseline = frame
        if action == "diff":
            return {"text": self.baseline.diff(frame)}
        return {"text": frame.render()}

    def handle(self, command):
        action = command["action"]
        t = self.terminal
        if action in ("start", "resize"):
            rows = command.get("rows", self.screen.lines)
            cols = command.get("cols", self.screen.columns)
            if action == "resize" and (rows, cols) == (self.screen.lines, self.screen.columns):
                return self.capture("screen", command.get("waitFor"))
            self.screen.resize(rows, cols)
            self.screen.dirty.clear()
            termios.tcsetwinsize(t.slave, (rows, cols))
        if action == "start":
            t.start(private=True)
        elif action == "send":
            data = command["text"].encode()
            # Drain redraws while typing large inputs, even if both PTY buffers fill.
            while data:
                readable, writable, _ = select.select([sys.stdin, t.master], [t.master], [])
                if sys.stdin in readable:
                    raise SystemExit
                if t.master in readable:
                    self.read()
                if writable:
                    data = data[os.write(t.master, data[:1024]):]
        elif action == "reply":
            for prefix in self.pending_requests():
                try:
                    (t.root / (prefix + "request")).unlink()
                except FileNotFoundError:
                    continue
                outcome = command.get("outcome", "text")
                if outcome == "text":
                    t.respond(smoke["result"](smoke["message"](command["text"])), prefix=prefix)
                else:
                    t.respond("{}", status={"http429": 429, "http500": 500}[outcome], prefix=prefix)
                break
            else:
                return {"text": "No mock request is waiting for a reply.", "error": True}
        return self.capture(action, command.get("waitFor"))


def run(t):
    config = t.root / "home/.bd"
    config.mkdir(mode=0o700)
    settings = {"provider": "openai", "model": "gpt-5.4-mini", "debug": True, "approval": "auto"}
    auth = {"openai": {"type": "api_key", "key": "sk-offline-dummy"}}
    for name, data in [("settings", settings), ("auth", auth)]:
        path = config / f"{name}.json"
        path.touch(mode=0o600)
        path.write_text(json.dumps(data))

    # Keep the original descriptor. Never follow paths changed by a shell command.
    log = config / "debug.log"
    log.touch(mode=0o600)
    with log.open("rb") as events, ExitStack() as stack:
        waiters = {}
        for prefix in REQUEST_PREFIXES:
            path = t.root / (prefix + "waiting")
            os.mkfifo(path, 0o600)
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            waiters[prefix] = stack.enter_context(os.fdopen(fd, "rb", buffering=0))
        display = Display(t, waiters)
        while True:
            ready = select.select([sys.stdin, t.master], [], [])[0]
            if t.master in ready:
                display.read()
            if sys.stdin not in ready:
                continue
            line = sys.stdin.readline()
            if not line:
                return
            command = json.loads(line)
            if command["action"] == "log":
                events.seek(max(0, os.fstat(events.fileno()).st_size - 32768))
                tail = events.read(32768).decode(errors="replace").splitlines()[-20:]
                result = {"text": "\n".join(tail) or "No debug events yet."}
            else:
                result = display.handle(command)
            print(json.dumps(result), flush=True)
            if result.get("exited"):
                return


if __name__ == "__main__":
    smoke["smoke"](run)
