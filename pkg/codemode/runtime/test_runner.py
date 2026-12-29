import io
import json
import struct
import subprocess
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import wasmtime

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner


READ = {"name": "read", "args": {"path": "index.txt", "offset": None, "limit": None}}
OUT = 196608
CAP = 327680
END = OUT + CAP
EXIT = '(import "wasi_snapshot_preview1" "proc_exit" (func $exit (param i32)))'
CALL = '(import "env" "bd_call_v1" (func $call (param i32 i32 i32 i32) (result i32)))'
FINISH = '(import "env" "bd_finish_v1" (func $finish (param i32 i32) (result i32)))'
SKIP = '(import "env" "bd_skip_v1" (func $skip (result i32)))'
WRITE = '(import "wasi_snapshot_preview1" "fd_write" (func $write (param i32 i32 i32 i32) (result i32)))'


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()


def reply(i=1, status="ok", output="", truncated=False):
    return compact({"id": i, "status": status, "output": output, "truncated": truncated}) + b"\n"


def module(body, data=b"", imports="", setup="", pages=8):
    escaped = "".join(f"\\{byte:02x}" for byte in data)
    return bytes(wasmtime.wat2wasm(f'''(module
        {EXIT} {CALL} {FINISH} {imports}
        (memory (export "memory") {pages})
        (data (i32.const 0) "{escaped}")
        {setup}
        (func (export "_start") (local $n i32) {body}))'''))


def call(length, ptr=0, out=OUT, cap=CAP):
    return f'(local.set $n (call $call (i32.const {ptr}) (i32.const {length}) (i32.const {out}) (i32.const {cap})))'


def finish(ptr=0, length=0):
    return f'(if (call $finish (i32.const {ptr}) (i32.const {length})) (then unreachable))'


def guest(requests: list[dict | bytes], output: str | None = "verified", *, imports="", expected=()) -> bytes:
    data = bytearray()
    body = ""
    for i, request in enumerate(requests):
        encoded = request if isinstance(request, bytes) else compact(request)
        body += call(len(encoded), len(data))
        data.extend(encoded)
        if expected:
            response = compact(expected[i])
            body += f'(if (i32.ne (local.get $n) (i32.const {len(response)})) (then unreachable))'
            for offset, byte in enumerate(response, OUT):
                body += f'(if (i32.ne (i32.load8_u (i32.const {offset})) (i32.const {byte})) (then unreachable))'
    if output is None:
        body += f'(if (call $finish (i32.const {OUT}) (local.get $n)) (then unreachable))'
    else:
        body += finish(len(data), len(output.encode()))
        data.extend(output.encode())
    return module(body, data, imports)


def exchange(wasm, messages=b""):
    incoming = io.BytesIO(messages)
    outgoing = io.BytesIO()
    with patch.object(sys, "stdin", SimpleNamespace(buffer=incoming)), patch.object(sys, "stdout", SimpleNamespace(buffer=outgoing)):
        if wasm is None:
            runner.main()
        else:
            runner.serve(wasm)
    return [json.loads(line, parse_float=Decimal) for line in outgoing.getvalue().splitlines()]


class RuntimeTests(unittest.TestCase):
    def rejected(self, wasm, messages=b"", calls=0):
        events = exchange(wasm, messages)
        self.assertEqual([event["op"] for event in events], ["call"] * calls + ["error"])
        self.assertEqual([event["id"] for event in events[:-1]], list(range(1, calls + 1)))
        self.assertLessEqual(len(events[-1]["output"].encode()), 16384)
        return events[-1]["output"]

    def test_four_calls(self):
        requests = [
            {"name": "read", "args": {"path": "template.txt", "offset": None, "limit": None}},
            {"name": "write", "args": {"path": "out/report.txt", "content": "TODO\n"}},
            {"name": "edit", "args": {"path": "out/report.txt", "edits": [{"old_text": "TODO", "new_text": "DONE"}]}},
            {"name": "bash", "args": {"command": "grep -q '^DONE$' out/report.txt", "reason": "check", "risk": "low", "approved": True}},
        ]
        replies = reply(output="TODO\n") + reply(2) + reply(3) + reply(4)
        events = exchange(guest(requests), replies)
        expected = [{"op": "call", "id": i, **request} for i, request in enumerate(requests, 1)]
        self.assertEqual(events, expected + [{"op": "done", "output": "verified"}])

    def test_reply_bytes(self):
        request = {"name": "read", "args": {"path": "你好\n.txt", "offset": 1, "limit": None}}
        wasm = guest([request], None)
        for status, output, truncated in [("ok", "", False), ("ok", "你好\n", True), ("error", "é", False),
                                          ("skipped", "", False), ("interrupted", "", False)]:
            with self.subTest(status=status, output=output):
                events = exchange(wasm, reply(1, status, output, truncated))
                result = compact({"status": status, "output": output, "truncated": truncated}).decode()
                self.assertEqual(events, [{"op": "call", "id": 1, **request}, {"op": "done", "output": result}])

    def test_nested_request_precision_and_framing(self):
        raw = (b'\r\n { "args":\r\n {"name": "mcp__docs__get_page", "arguments": {"pages": [null,'
               b'{"id": 123456789012345678901234567890, "values": [0.123456789012345678900, -0.00, 1e-999, 1e400, -1e999]},'
               b'{"name":"a\\r\\nb"}]}},\n"name":"call_tool"\n}\r\n')
        call_event, done = exchange(guest([raw]), reply())
        self.assertEqual(call_event, {"op": "call", "id": 1, **json.loads(raw, parse_float=Decimal)})
        values = call_event["args"]["arguments"]["pages"][1]["values"]
        self.assertEqual([str(x) for x in values], ["0.123456789012345678900", "-0.00", "1E-999", "1E+400", "-1E+999"])
        self.assertEqual(done, {"op": "done", "output": "verified"})
        for duplicate in [b'"\\u0069d":5, "id"', b'"id":null, "id"']:
            bad = raw.replace(b'"id"', duplicate)
            self.assertEqual(self.rejected(guest([bad])), "duplicate JSON key")

    def test_invalid_tool_requests(self):
        for raw in [b'\xff', b'', b'null', b'[]', b'{}', b'{"name":1,"args":{}}', b'{"name":1e400,"args":{}}',
                    b'{"name":"read","args":[]}',
                    b'{"name":"read","args":{},"id":1}', b'{"name":"read","args":{},"role":"main"}',
                    b'{"name":"read","name":"bash","args":{}}', b'{"name":"read","args":{"x":[{"k":1,"\\u006b":2}]}}',
                    b'{"name":"read","args":{"x":NaN}}', b'{"name":"read","args":{"x":Infinity}}',
                    b'{"name":"read","args":{"x":-Infinity}}', b'{"name":"read","args":{"x":"\\ud800"}}',
                    compact(READ) + b'{}', compact(READ).decode().encode('utf-16')]:
            with self.subTest(raw=raw):
                error = self.rejected(module(call(len(raw)) + finish(), raw))
                self.assertNotIn("read", error)

    def test_ranges(self):
        data = compact(READ)
        for options in [{"ptr": -1}, {"ptr": END - 2}, {"ptr": 0x7fffffff}, {"out": -1}, {"out": OUT + 1},
                        {"out": 0x7fffffff}, {"cap": CAP - 1}, {"cap": -1}, {"cap": 0x7fffffff}]:
            with self.subTest(options=options):
                self.rejected(module(call(len(data), **options) + finish(), data))
        for body in [call(-1), finish(-1), finish(0, -1), finish(END, 1), finish(0x7fffffff, 1)]:
            self.rejected(module(body, data))
        self.assertEqual(runner.run_guest(module(finish(END))), "")
        self.assertEqual(exchange(module(call(len(data)) + finish(), data), reply())[-1]["op"], "done")

    def test_output_and_terminal_state(self):
        limit = "😄" * 4096
        self.assertEqual(runner.run_guest(guest([], limit)), limit)
        self.rejected(guest([], limit + "a"))
        self.rejected(module(finish(0, 1), b"\xc3"))
        for body in ["", "(call $exit (i32.const 0))", finish() * 2, finish() + call(len(compact(READ))),
                     finish() + " unreachable", "unreachable " + finish()]:
            self.rejected(module(body, compact(READ)))
        self.assertEqual(runner.run_guest(module(finish() + " (call $exit (i32.const 0)) unreachable")), "")
        self.assertEqual(self.rejected(module(finish() + " (call $exit (i32.const 1))")), "guest exit 1")
        self.assertEqual(self.rejected(module("(loop $spin (br $spin))" + call(len(compact(READ))), compact(READ))), "guest fuel exhausted")

    def test_skip_requires_explicit_terminal_after_skipped_call(self):
        request = compact({"name": "bash", "args": {"command": "true", "reason": "skip", "risk": "low", "approved": False}})
        action = call(len(request))
        skip = "(drop (call $skip))"
        declined = reply(status="skipped")
        self.assertEqual(exchange(module(action + skip, request, SKIP), declined)[-1], {"op": "skipped", "output": ""})
        self.rejected(module(skip, imports=SKIP))
        self.rejected(module(action + skip, request, SKIP), reply(), calls=1)
        for suffix in [skip + skip, skip + action, skip + finish(), finish() + skip, skip + " unreachable",
                       skip + "(call $exit (i32.const 1))", "(call $exit (i32.const 1))"]:
            self.rejected(module(action + suffix, request, SKIP), declined, calls=1)

    def test_no_guest_stdio(self):
        fake = compact({"op": "call", "id": 1, **READ}) + b"\n"
        data = struct.pack("<II", 16, len(fake)) + bytes(8) + fake
        for fd in [1, 2]:
            write = f'(if (call $write (i32.const {fd}) (i32.const 0) (i32.const 1) (i32.const 8)) (then unreachable))'
            check = f'(if (i32.ne (i32.load (i32.const 8)) (i32.const {len(fake)})) (then unreachable))'
            self.assertEqual(exchange(module(write + check + finish(), data, WRITE)), [{"op": "done", "output": ""}])
            self.rejected(module(write + finish(), struct.pack("<II", 0xffffffff, 1), WRITE))

    def test_init_and_imports(self):
        data = compact(READ)
        for init in [call(len(data)), finish(), "(call $exit (i32.const 0))"]:
            setup = f'(func $init (local $n i32) {init}) (start $init)'
            self.rejected(module(finish(), data, setup=setup))
        bad = CALL.replace("$call", "$bad")
        for extra in [bad.replace("bd_call_v1", "bd_call_v2"), bad.replace("i32)", "i64)"),
                      bad.replace("i32)", "v128)"), '(import "env" "memory" (memory 1))',
                      *(f'(import "wasi_snapshot_preview1" "{name}" (func))' for name in ["fd_read", "path_open", "environ_get", "sock_recv"])]:
            with self.subTest(extra=extra):
                self.rejected(module(call(len(data)) + finish(), data, extra))

    def test_invalid_exports_and_modules(self):
        for memory, start in [("", '(func (export "_start"))'), ('(func (export "memory"))', '(func (export "_start"))'),
                              ('(memory (export "memory") 1)', ''), ('(memory (export "memory") 1)', '(func (export "_start") (param i32))'),
                              ('(memory (export "memory") 1)', '(func (export "_start") (param v128))'),
                              ('(memory (export "memory") 1)', '(func (export "_start") (result i32) i32.const 0)')]:
            error = self.rejected(wasmtime.wat2wasm(f'(module {memory} {start})'))
            self.assertEqual(error, "invalid guest exports")
        self.rejected(b"(module)")
        self.rejected(b"\0asm\1\0\0\0bad")
        base = guest([], "ok")
        padding = 4 * 1024**2 - len(base) - 5
        size = bytes([128 | (padding >> i & 127) for i in (0, 7, 14)] + [padding >> 21])
        exact = base + b"\0" + size + bytes(padding)
        self.assertEqual(runner.run_guest(exact), "ok")
        self.rejected(exact + b"\0")

    def test_fuel_boundary(self):
        wasm = guest([READ])
        with patch.object(runner, "FUEL", 2):
            self.assertEqual(exchange(wasm, reply())[-1]["op"], "done")
        with patch.object(runner, "FUEL", 1):
            self.assertEqual(self.rejected(wasm), "guest fuel exhausted")

    def test_memory_and_table(self):
        check = '(if (i32.ne (memory.grow (i32.const 1)) (i32.const -1)) (then unreachable))'
        self.assertEqual(runner.run_guest(module(check + finish(), pages=1024, setup="(table 65536 funcref)")), "")
        self.rejected(module(finish(), pages=1025))
        self.rejected(module(finish(), setup="(table 65537 funcref)"))
        self.rejected(module(finish(), setup="(table 1 funcref) (table 1 funcref)"))

    def test_request_budgets(self):
        data = compact(READ).ljust(131072)
        responses = b"".join(reply(i) for i in range(1, 34))
        self.rejected(module(call(len(data) + 1) + finish(), data + b" "))
        full = call(len(data)) * 8
        self.assertEqual(exchange(module(full + finish(), data), responses)[-1]["op"], "done")
        extra = call(len(data)) * 7 + call(len(data) - len(compact(READ)) + 1) + call(len(compact(READ)))
        self.rejected(module(extra + finish(), data), responses, calls=8)
        self.assertEqual(exchange(guest([READ] * 32), responses)[-1]["op"], "done")
        self.rejected(guest([READ] * 33), responses, calls=32)

    def test_private_request_line_budget(self):
        outgoing = io.BytesIO()
        with patch.object(sys, "stdout", SimpleNamespace(buffer=outgoing)):
            runner.send_line(b" " * (256 * 1024))
            with self.assertRaisesRegex(runner.Failure, "host message too large"):
                runner.send_line(b" " * (256 * 1024 + 1))
        self.assertEqual(outgoing.getvalue(), b" " * (256 * 1024) + b"\n")

    def test_reply_budget(self):
        output = "x" * (CAP - len(reply()) + 1)
        wasm = guest([READ])
        self.assertEqual(exchange(wasm, reply(output=output))[-1], {"op": "done", "output": "verified"})
        self.rejected(wasm, reply(output=output + "x"), calls=1)
        maximum = b"".join(reply(i, output="x" * (CAP + 1 - len(reply(i)))) for i in range(1, 33))
        self.assertEqual(len(maximum) - 32, 10 * 1024**2)
        self.assertEqual(exchange(guest([READ] * 32), maximum)[-1]["op"], "done")
        self.rejected(guest([READ] * 33), maximum, calls=32)

    def test_bad_or_late_reply_stops_dispatch(self):
        wasm = guest([READ, READ, READ])
        for bad in [b"\xff\n", b"{}\n", b"[]\n", reply(i=True), reply(i=1.0), reply(i=2), reply(status="OK"),
                    reply(truncated=0), reply(output=None), reply().replace(b'{', b'{"id":1,'),
                    reply().replace(b'{', b'{"extra":1,'), reply().replace(b'""', b'"\\ud800"')]:
            with self.subTest(bad=bad):
                self.rejected(wasm, bad + reply() + reply(2) + reply(3), calls=1)
        self.rejected(wasm, reply() + reply() + reply(3), calls=2)

    def test_ipc_lost_after_write(self):
        write = {"name": "write", "args": {"path": "file", "content": "one"}}
        self.rejected(guest([write, write]), reply()[:-1], calls=1)
        child = f'''
import sys
sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
import runner
runner.serve({guest([write, write])!r})
'''
        with subprocess.Popen([sys.executable, "-I", "-B", "-c", child], cwd="/", env={},
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            effect = json.loads(proc.stdout.readline())
            self.assertEqual(effect, {"op": "call", "id": 1, **write})
            out, err = proc.communicate(timeout=5)
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(err, b"")
            self.assertEqual(json.loads(out)["op"], "error")


class ScriptTests(unittest.TestCase):
    def setUp(self):
        self.compiler = Mock()
        self.compiler.compile_guest.return_value = guest([], "ok")
        for change in [patch.dict(sys.modules, compiler=self.compiler), patch.object(sys, "argv", ["runner.py"]),
                       patch.object(sys, "path", sys.path.copy()), patch.object(runner, "limit_resources")]:
            change.start()
            self.addCleanup(change.stop)

    def test_first_line(self):
        code = "é" * 8192
        for raw in [b'{}\n', b'{"code":null,"auto":true}\n', b'{"code":"","auto":1}\n',
                    b'{"code":"","code":"","auto":false}\n', b'{"code":"","auto":false,"role":"x"}\n',
                    compact({"code": code + "a", "auto": False}) + b"\n"]:
            self.assertEqual(exchange(None, raw)[0]["op"], "error")
        self.compiler.compile_guest.assert_not_called()
        events = exchange(None, compact({"code": code, "auto": True}) + b"\n")
        self.assertEqual(events, [{"op": "done", "output": "ok"}])
        self.compiler.compile_guest.assert_called_once_with(code, True)

    def test_diagnostics(self):
        raw = b'{"code":"","auto":false}\n'
        self.compiler.compile_guest.side_effect = ValueError("a" + "é" * 8192)
        self.assertEqual(exchange(None, raw), [{"op": "error", "output": "a" + "é" * 8191}])
        self.compiler.compile_guest.side_effect = RuntimeError("secret")
        self.assertNotIn("secret", exchange(None, raw)[0]["output"])

    def test_probe(self):
        for mode in ["--probe", "--probe-v2"]:
            with patch.object(sys, "argv", ["runner.py", mode]), patch.object(sys, "stdout", Mock()) as stdout:
                self.compiler.probe.return_value = True
                self.assertEqual(runner.main(), 0)
                self.compiler.probe.return_value = False
                self.assertNotEqual(runner.main(), 0)
                with patch.object(runner, "version", return_value="0"):
                    self.assertNotEqual(runner.main(), 0)
                with patch.object(self.compiler, "probe", lambda: True):
                    self.assertEqual(runner.main(), 0 if mode == "--probe" else 1)
                self.assertFalse(stdout.mock_calls)
        self.compiler.compile_guest.assert_not_called()


if __name__ == "__main__":
    unittest.main()
