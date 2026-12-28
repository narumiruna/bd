# /// script
# requires-python = ">=3.11"
# dependencies = ["pyte==0.8.2", "wcwidth==0.9.6"]
# ///
"""One offline bd PTY per Pi tool session. Exchange one JSON line per action."""

import json
import os
from pathlib import Path
import runpy
import select
import sys
import termios
import time

import pyte
from wcwidth import iter_graphemes, wcswidth


smoke = runpy.run_path(str(Path(__file__).with_name("bd-smoke.py")))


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


class Display:
    def __init__(self, terminal):
        self.terminal = terminal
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
            previous, self.state = self.state, match[1].decode()
            if previous == "working" and self.state != "working":
                # Esc can cancel curl before the driver answers it.
                (self.terminal.root / "request").unlink(missing_ok=True)
        self.partial = raw[consumed:][-64:]

    def snapshot(self):
        screen = self.screen
        cursor = screen.cursor
        position = "hidden" if cursor.hidden else f"{cursor.x + 1},{cursor.y + 1}"
        header = f"bd {screen.columns}x{screen.lines} | {self.state} | cursor {position}"
        return header + "\n" + "\n".join(row.rstrip() for row in screen.display)

    def capture(self, action, expected):
        # Wait for a redraw, then drain bursts. A busy bd repaints its timer
        # periodically, so never wait for the entire stream to stop.
        deadline = time.monotonic() + (3 if expected or action == "start" else 1)
        quiet = 0 if action == "screen" else deadline
        while True:
            now = time.monotonic()
            timeout = max(0, min(quiet, deadline) - now)
            ready = select.select([sys.stdin, self.terminal.master], [], [], timeout)[0]
            if sys.stdin in ready:  # Pi has closed the pipe; requests never overlap.
                raise SystemExit
            if now < deadline and self.terminal.master in ready:
                self.read()
                quiet = time.monotonic() + 0.06
                continue
            text = self.snapshot()
            code = self.terminal.proc.poll()
            if code is not None:
                message = f"bd exited ({code})" + ("\n" + text if code else "")
                return {"text": message, "exited": True, "error": code != 0}
            if not expected or expected in text:
                return {"text": text}
            if time.monotonic() >= deadline:
                return {"text": "Timed out waiting for screen text.\n" + text, "error": True}
            quiet = deadline

    def handle(self, command):
        action = command["action"]
        t = self.terminal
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
        elif action == "resize":
            rows, cols = command["rows"], command["cols"]
            self.screen.resize(rows, cols)
            termios.tcsetwinsize(t.slave, (rows, cols))
        elif action == "reply":
            for prefix in ("", "summary-"):
                try:
                    (t.root / (prefix + "request")).unlink()
                except FileNotFoundError:
                    continue
                t.respond(smoke["result"](smoke["message"](command["text"])), prefix=prefix)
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
    with log.open("rb") as events:
        display = Display(t)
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
