import json
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import wasmtime

import compiler
import test_runner


TOOLCHAIN = Path("/usr/local/lib/bd-codemode/toolchain")
REPORT = '''let text = Tools.read("template.txt")?
let _ = Tools.write("out/report.txt", text)?
let edits: Vec<Edit> = [Edit { old_text: "TODO", new_text: "DONE" }]
let _ = Tools.edit("out/report.txt", edits)?
let _ = Tools.bash(r"grep -q '^DONE$' out/report.txt"@@APPROVAL@@)?
return "verified"'''


def descendants(pid):
    try:
        children = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
    except OSError:
        return
    for child in children:
        yield int(child)
        yield from descendants(int(child))


class CompilerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stage = tempfile.TemporaryDirectory(dir="/tmp")
        cls.addClassCleanup(stage.cleanup)
        root = Path(stage.name)
        for filename in ("guest.blood.txt", "auto.blood.txt", "yolo.blood.txt"):
            shutil.copyfile(compiler._ROOT / filename, root / filename)
        (root / "toolchain").symlink_to(TOOLCHAIN)
        change = patch.object(compiler, "_ROOT", root)
        change.start()
        cls.addClassCleanup(change.stop)

    def test_probe(self):
        self.assertTrue(compiler.probe())
        with patch.object(compiler, "_run", return_value=(0, b"blood 0.0.24 (old)", b"")):
            self.assertFalse(compiler.probe())
        with patch.object(compiler, "_sandbox", side_effect=OSError("/private")):
            self.assertFalse(compiler.probe())
            with self.assertRaisesRegex(ValueError, "^Isolated Blood compiler unavailable[.]$"):
                compiler.compile_guest('return "ok"', False)

    def test_existing_host_threads_do_not_consume_the_compiler_limit(self):
        stop = threading.Event()
        threads = []
        try:
            for _ in range(130):
                worker = threading.Thread(target=stop.wait)
                worker.start()
                threads.append(worker)
            self.assertTrue(compiler.probe())
        finally:
            stop.set()
            for worker in threads:
                worker.join()

    def test_incomplete_toolchain(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(compiler, "_ROOT", Path(directory)):
            for name in ("guest.blood.txt", "auto.blood.txt", "yolo.blood.txt"):
                shutil.copyfile(Path(__file__).with_name(name), compiler._ROOT / name)
            store = Path(directory) / "toolchain" / "std-store"
            store.mkdir(parents=True)
            (store.parent / "blood").symlink_to(TOOLCHAIN / "blood")
            self.assertFalse(compiler.probe())

    def test_same_bridge_for_blood_and_wat(self):
        code = '''let body = Tools.read("例.txt") catch { error => return std.json.encode(error) }
return std.json.encode(ToolError { status: "ok", output: body, truncated: false })'''
        blood = compiler.compile_guest(code, True)
        read = {"name": "read", "args": {"path": "例.txt", "offset": None, "limit": None}}
        wat = test_runner.guest([read], None)
        for label, wasm in [("Blood", blood), ("WAT", wat)]:
            with wasmtime.Engine() as engine, wasmtime.Module(engine, wasm) as module:
                imports = {(item.module, item.name) for item in module.imports}
                print(label, sorted(imports))
                self.assertEqual(imports, {("env", "bd_call_v1"), ("env", "bd_finish_v1"), ("wasi_snapshot_preview1", "proc_exit")})
            for status, text, truncated in [("ok", "", False), ("ok", "Error: 你好", False), ("error", "é", False),
                                             ("ok", "三", True), ("skipped", "", False), ("interrupted", "", False)]:
                with self.subTest(label=label, status=status, truncated=truncated):
                    reply = test_runner.reply(1, status, text, truncated)
                    call, final = test_runner.exchange(wasm, reply)
                    self.assertEqual(call, {"op": "call", "id": 1, **read})
                    self.assertEqual(final["op"], "done")
                    self.assertEqual(json.loads(final["output"]), {"status": status, "output": text, "truncated": truncated})

    def test_cold_builds(self):
        for auto in (False, True):
            approval = ', "Verify the report", "low", true' if auto else ""
            start = time.monotonic()
            wasm = compiler.compile_guest(REPORT.replace("@@APPROVAL@@", approval), auto)
            print(f"auto={auto}: {time.monotonic() - start:.2f}s cold, {len(wasm)} bytes")
            self.assertTrue(wasm.startswith(b"\0asm\1\0\0\0"))
            self.assertIn(b"bd_call_v1", wasm)
            self.assertIn(b"bd_finish_v1", wasm)
            self.assertIn(b"bd_skip_v1", wasm)

    def test_public_diagnostics(self):
        for auto in (False, True):
            with self.assertRaisesRegex(ValueError, r"^Blood line 2, column \d+: syntax error[.]$"):
                compiler.compile_guest('let msg = "/tmp/private"\nlet x = @', auto)
        with self.assertRaisesRegex(ValueError, r"^Blood line 1, column \d+: \w"):
            compiler.compile_guest('return Tools.bash("true")?', True)
        other = b"[load] rejected syntax_error: /private at other.blood:4:1\n4 | secret"
        self.assertEqual(compiler._diagnostic(other, 3, 1), "Blood compilation failed.")

    def test_bounds_and_verbatim_code(self):
        code = 'return "@@CODE@@ @@BASH@@ 名"\r\n'
        code += " " * (16384 - len(code.encode()))
        magic = b"\0asm\1\0\0\0"
        module = magic.ljust(4 << 20, b"x")
        with patch.object(compiler, "_prepare"), patch.object(compiler, "_run") as run:
            run.return_value = (0, module, b"")
            self.assertEqual(compiler.compile_guest(code, True), module)
            self.assertIn(code.encode(), run.call_args.args[-1])
            for bad in (code + "a", "\ud800"):
                with self.assertRaisesRegex(ValueError, "Invalid CodeMode input"):
                    compiler.compile_guest(bad, True)
            run.assert_called_once()
            for bad in (module + b"x", b"not-wasm"):
                run.return_value = (0, bad, b"")
                with self.assertRaisesRegex(ValueError, "Invalid or oversized"):
                    compiler.compile_guest(code, True)

    def test_sandbox(self):
        driver = '''
import os
assert os.getuid() == os.getgid() == 65534
assert dict(os.environ) == {"PATH": "/bin", "HOME": "/tmp", "PWD": "/tmp/work"}
assert os.getcwd() == "/tmp/work"
assert os.read(0, 1) == b""
for fd in range(3, 128):
    try:
        os.fstat(fd)
    except OSError:
        continue
    raise AssertionError(fd)
for path in ["/home", "/bd", "/etc", "/opt", "/usr/local", "/bin/sh", "/bin/blood-dev", "/proc/sys"]:
    assert not os.path.exists(path), path
for path in ["/", "/bin/blood", "/bin/std-store", "/bin/clang", "/bin/wasm-ld", "package.blood", "main.blood"]:
    assert os.statvfs(path).f_flag & os.ST_RDONLY, path
assert open("main.blood", "rb").read() == b"fixture"
stats = os.statvfs("/tmp")
assert stats.f_blocks * stats.f_frsize == 384 << 20
assert not os.path.exists("marker")
open("marker", "w").close()
'''
        with patch.dict(os.environ, PRIVATE_TOKEN="test"), patch.object(compiler, "_DRIVER", driver):
            with tempfile.TemporaryFile(dir="/tmp") as private:
                os.set_inheritable(private.fileno(), True)
                deadline = time.monotonic() + 5
                command = compiler._sandbox(deadline)
                for _ in range(2):
                    status, _, error = compiler._run(command, deadline, b"fixture")
                    self.assertEqual(status, 0, error)

    def test_timeout(self):
        with patch.object(compiler, "_TIMEOUT", 0.3), patch.object(compiler, "_DRIVER", "import time; time.sleep(20)"):
            with self.assertRaisesRegex(ValueError, "timed out"):
                compiler.compile_guest('return "ok"', False)

    def test_limits_and_runner_death(self):
        script = '''
import sys, compiler
from pathlib import Path
compiler._ROOT = Path(sys.argv[1])
compiler.compile_guest('return "ok"', False)
'''
        proc = subprocess.Popen([sys.executable, "-B", "-c", script, compiler._ROOT],
                                cwd=Path(__file__).parent, env={}, start_new_session=True)
        try:
            deadline = time.monotonic() + 10
            while True:
                children = list(descendants(proc.pid))
                if children:
                    guest = children[-1]
                    try:
                        args = Path(f"/proc/{guest}/cmdline").read_bytes()
                    except OSError:
                        args = b""
                    if args.startswith(b"/bin/blood\0build\0"):
                        break
                self.assertLess(time.monotonic(), deadline, "Blood build not found")
                time.sleep(0.02)
            status = Path(f"/proc/{guest}/status").read_text()
            self.assertIn("NoNewPrivs:\t1", status)
            self.assertIn("CapEff:\t0000000000000000", status)
            for ns in ("net", "pid", "mnt", "user"):
                self.assertNotEqual(os.readlink(f"/proc/{guest}/ns/{ns}"), os.readlink(f"/proc/self/ns/{ns}"))
            for limit, cap in [(resource.RLIMIT_AS, 3 << 30), (resource.RLIMIT_CPU, 35),
                               (resource.RLIMIT_NPROC, 128), (resource.RLIMIT_NOFILE, 128),
                               (resource.RLIMIT_FSIZE, 64 << 20), (resource.RLIMIT_CORE, 0)]:
                self.assertEqual(resource.prlimit(guest, limit), (cap, cap))
        finally:
            proc.kill()
            proc.wait()
        deadline = time.monotonic() + 3
        while any(Path(f"/proc/{p}").exists() for p in children):
            self.assertLess(time.monotonic(), deadline, "orphaned compiler process")
            time.sleep(0.02)


if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        TOOLCHAIN = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main()
