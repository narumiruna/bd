import os
import re
import subprocess
import sys
import time
from pathlib import Path


_ROOT = Path(__file__).resolve().parent
_CODE_LIMIT = 16 * 1024
_WASM_LIMIT = 4 * 1024 * 1024
_TIMEOUT = 45
_BASIC_PROBE = b"namespace guest\n\npub fn main() -> u8 { 0 }\n"
_EXTENDED_PROBE = '''let sources = Tools.list_namespaces()?
let _ = Tools.list_tools(sources[0].name)?
let tools = Tools.search_tools("probe")?
let tool = Tools.describe_tool(tools[0].name)?
let result = Tools.call_tool(tool.name, std.json.object().finish()) catch {
    error => return std.json.encode(error.result())
}
return std.json.encode(result.content)'''
_PACKAGE = b'''Package {
    name: "guest"
    entry: "guest.main"
    ffi: Ffi { symbols: ["bd_call_v1", "bd_finish_v1", "bd_skip_v1"], common: Link { ld_flags: ["--allow-undefined", "--export-memory"] } }
    caps: [.Stdio]
}
'''

_DRIVER = '''
import os, sys

os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:4])

def run(*args, actions=()):
    pid = os.posix_spawn(args[0], args, os.environ, file_actions=actions)
    if os.waitpid(pid, 0)[1]:
        sys.exit(1)

if sys.argv[1] == "probe":
    run("/bin/blood", "--version")
    run("/bin/blood", "check", "--format=compact")
    run("/bin/clang", "--target=wasm32-wasip1", "-c", "-x", "c", "-", "-o", "test.o")
    run("/bin/wasm-ld", "--no-entry", "test.o", "-o", "test.wasm")
else:
    run("/bin/blood", "build", "guest.main", "--target", "wasm32-wasip1", "-o", "guest.wasm",
        "--format=compact", "--no-color", actions=[(os.POSIX_SPAWN_DUP2, 2, 1)])
    with open("guest.wasm", "rb") as module:
        sys.stdout.buffer.write(module.read(int(sys.argv[1]) + 1))
'''


def _template(auto):
    guest = (_ROOT / "guest.blood.txt").read_text(encoding="utf-8")
    bash = (_ROOT / ("auto.blood.txt" if auto else "yolo.blood.txt")).read_text(encoding="utf-8")
    if not bash.strip() or guest.count("@@BASH@@") != 1 or guest.count("@@CODE@@") != 1:
        raise ValueError
    return guest.replace("@@BASH@@", bash)


def _sandbox(deadline):
    if sys.platform != "linux" or not os.getuid() or not os.geteuid():
        raise ValueError
    loader = {
        "x86_64": "/lib64/ld-linux-x86-64.so.2",
        "aarch64": "/lib/ld-linux-aarch64.so.1",
    }.get(os.uname().machine)
    if not loader:
        raise ValueError
    toolchain = (_ROOT / "toolchain").resolve(strict=True)
    store = toolchain / "std-store"
    if not (store / "sysroot.k2").is_file() or not any(p.is_file() for p in (store / "k2-std").glob("*/std.pack")):
        raise ValueError
    if Path("/usr/bin/bwrap").stat().st_mode & 0o4000:
        raise ValueError
    python = Path("/usr/bin/python3").resolve(strict=True)
    stdlib = Path("/usr/lib") / python.name
    command = [
        "/usr/bin/bwrap",
        "--unshare-all", "--unshare-user", "--disable-userns", "--die-with-parent",
        "--new-session", "--uid", "65534", "--gid", "65534", "--cap-drop", "ALL",
        "--clearenv", "--setenv", "PATH", "/bin", "--setenv", "HOME", "/tmp",
        "--dev-bind", "/dev/null", "/dev/null", "--symlink", "/bin/blood", "/proc/self/exe",
        "--size", str(384 << 20), "--tmpfs", "/tmp", "--dir", "/tmp/work", "--chdir", "/tmp/work",
        "--ro-bind", store, "/bin/std-store", "--dir", stdlib / "lib-dynload",
    ]
    files = {loader, stdlib / "os.py"}
    for name in ("__init__.py", "aliases.py", "utf_8.py"):
        files.add(stdlib / "encodings" / name)
    for binary in (toolchain / "blood", Path("/usr/bin/clang"), Path("/usr/bin/wasm-ld"),
                   Path("/usr/bin/prlimit"), Path("/usr/bin/python3")):
        command.extend(["--ro-bind", binary, "/bin/" + binary.name])
        deps = subprocess.check_output(
            [loader, "--list", binary], env={}, cwd="/", stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=deadline - time.monotonic(), text=True,
        )
        files.update(re.findall(r"=> (/\S+)", deps))
    for path in files:
        command.extend(["--ro-bind", path, path])
    return command


def _buffer():
    return os.fdopen(os.memfd_create("bd-compile"), "w+b")


def _run(command, deadline, source, *, probe=False):
    with _buffer() as package, _buffer() as main, _buffer() as output, _buffer() as errors:
        package.write(_PACKAGE)
        package.seek(0)
        main.write(source)
        main.seek(0)
        args = command + [
            "--ro-bind-data", str(package.fileno()), "/tmp/work/package.blood",
            "--ro-bind-data", str(main.fileno()), "/tmp/work/main.blood",
            "--remount-ro", "/", "--", "/bin/prlimit", "--core=0", "--cpu=35", f"--as={3 << 30}",
            "--nproc=128", "--nofile=128", f"--fsize={64 << 20}", "--", "/bin/python3", "-ISB", "-c", _DRIVER,
            "probe" if probe else str(_WASM_LIMIT),
        ]
        result = subprocess.run(
            args, env={}, cwd="/", stdin=subprocess.DEVNULL, stdout=output, stderr=errors,
            pass_fds=(package.fileno(), main.fileno()), timeout=deadline - time.monotonic(),
        )
        return result.returncode, os.pread(output.fileno(), _WASM_LIMIT + 1, 0), os.pread(errors.fileno(), 65536, 0)


def _prepare(deadline, source=_BASIC_PROBE):
    command = _sandbox(deadline)
    status, version, _ = _run(command, deadline, source, probe=True)
    if status or not version.startswith(b"blood 0.0.25 "):
        raise ValueError
    return command


def probe(*, extended=False) -> bool:
    try:
        deadline = time.monotonic() + 3
        _template(False)
        template = _template(True)
        source = template.replace("@@CODE@@", _EXTENDED_PROBE).encode() if extended else _BASIC_PROBE
        _prepare(deadline, source)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return False
    return True


def _diagnostic(errors, offset, lines):
    match = re.search(
        rb"^\[[a-z]+\] rejected ([a-z_]{1,64}): [^\n]* at main\.blood:([0-9]{1,8}):([0-9]{1,8})",
        errors, re.MULTILINE,
    )
    if not match:
        return "Blood compilation failed."
    kind, row, column = match.groups()
    line = int(row) - offset
    if not 1 <= line <= lines:
        line = lines if line > lines or kind == b"unclosed_delimiter" else 1
        column = b"1"
    return f"Blood line {line}, column {int(column)}: {kind.decode().replace('_', ' ')}."


def compile_guest(code: str, auto: bool) -> bytes:
    deadline = time.monotonic() + _TIMEOUT
    if not isinstance(code, str) or type(auto) is not bool or len(code) > _CODE_LIMIT:
        raise ValueError("Invalid CodeMode input.")
    try:
        if len(code.encode()) > _CODE_LIMIT:
            raise ValueError("Invalid CodeMode input.")
    except UnicodeEncodeError:
        raise ValueError("Invalid CodeMode input.") from None
    try:
        template = _template(auto)
        offset = template.partition("@@CODE@@")[0].count("\n")
        source = template.replace("@@CODE@@", code).encode()
        command = _prepare(deadline)
        status, module, errors = _run(command, deadline, source)
    except subprocess.TimeoutExpired:
        raise ValueError("Blood compilation timed out.") from None
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        raise ValueError("Isolated Blood compiler unavailable.") from None
    if status:
        raise ValueError(_diagnostic(errors, offset, code.count("\n") + 1))
    if len(module) > _WASM_LIMIT or not module.startswith(b"\0asm\1\0\0\0"):
        raise ValueError("Invalid or oversized Blood module.")
    return module
