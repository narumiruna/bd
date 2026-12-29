import json
import resource
import struct
import sys
from importlib.metadata import version
from pathlib import Path


MAX_CODE = 16 * 1024
MAX_MODULE = 4 * 1024 * 1024
MAX_MEMORY = 64 * 1024 * 1024
MAX_REQUEST = 128 * 1024
MAX_REQUESTS = 1024 * 1024
MAX_CALLS = 32
MAX_REPLY = 327680
MAX_OUTPUT = 16 * 1024
FUEL = 500_000_000


class Failure(Exception):
    pass


class Exit(Exception):
    pass


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise Failure("duplicate JSON key")
    return obj


def decode(data, keys, **options):
    obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique_object, **options)
    if not isinstance(obj, dict) or obj.keys() != keys:
        raise Failure("invalid JSON fields")
    return obj


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def receive(limit, keys):
    line = sys.stdin.buffer.readline(limit + 2)
    if len(line) > limit + 1 or not line.endswith(b"\n"):
        raise Failure("missing or oversized host message")
    return decode(line, keys)


def send(obj):
    send_line(encode(obj))


def send_line(line):
    if len(line) > 256 * 1024:
        raise Failure("host message too large")
    sys.stdout.buffer.write(line + b"\n")
    sys.stdout.buffer.flush()


def call_line(raw, call_id):
    request = decode(raw, {"name", "args"}, parse_int=lambda _: None, parse_float=lambda _: None)
    if not isinstance(request["name"], str) or not isinstance(request["args"], dict):
        raise Failure("invalid tool request")
    encode(request)
    header = encode({"op": "call", "id": call_id})
    fields = raw.lstrip()[1:].translate(None, b"\r\n")
    return header[:-1] + b"," + fields


def check_range(size, ptr, length):
    if ptr < 0 or length < 0 or ptr + length > size:
        raise Failure("invalid guest memory range")


def region(caller, ptr, length):
    memory = caller.get("memory")
    check_range(memory.data_len(caller), ptr, length)
    return memory


def read(caller, ptr, length):
    memory = region(caller, ptr, length)
    return memory.read(caller, ptr, ptr + length)


class Bridge:
    def __init__(self):
        self.started = False
        self.output = None
        self.last_skipped = False
        self.skipped = False
        self.calls = 0
        self.request_bytes = 0

    def active(self):
        if not self.started or self.output is not None:
            raise Failure("guest not running")

    def call(self, caller, ptr, length, out, cap):
        self.active()
        if self.calls >= MAX_CALLS or length > MAX_REQUEST or self.request_bytes + length > MAX_REQUESTS:
            raise Failure("tool request limit exceeded")
        if cap < MAX_REPLY:
            raise Failure("guest reply buffer too small")
        region(caller, out, cap)
        line = call_line(read(caller, ptr, length), self.calls + 1)
        self.calls += 1
        self.request_bytes += length
        send_line(line)
        reply = receive(MAX_REPLY, {"id", "status", "output", "truncated"})
        if (type(reply["id"]) is not int or reply.pop("id") != self.calls
                or reply["status"] not in ("ok", "error", "skipped", "interrupted")
                or not isinstance(reply["output"], str) or not isinstance(reply["truncated"], bool)):
            raise Failure("invalid host reply")
        self.last_skipped = reply["status"] == "skipped"
        data = encode(reply)
        if len(data) > MAX_REPLY:
            raise Failure("host reply too large")
        return region(caller, out, cap).write(caller, data, out)

    def finish(self, caller, ptr, length):
        self.active()
        if length > MAX_OUTPUT:
            raise Failure("guest output too large")
        self.output = read(caller, ptr, length).decode("utf-8")
        return 0

    def skip(self, caller):
        self.active()
        if not self.last_skipped:
            raise Failure("no skipped call to propagate")
        self.skipped = True
        self.output = ""
        return 0

    def proc_exit(self, caller, code):
        if not self.started:
            raise Failure("exit during initialization")
        if code:
            raise Failure(f"guest exit {code & 0xffffffff}")
        raise Exit

    def fd_write(self, caller, fd, ptr, count, written):
        self.active()
        if fd not in (1, 2) or count > 1024:
            raise Failure("invalid guest stream write")
        vectors = read(caller, ptr, count * 8)
        memory = region(caller, written, 4)
        size = memory.data_len(caller)
        total = 0
        for start, length in struct.iter_unpack("<II", vectors):
            check_range(size, start, length)
            total += length
        memory.write(caller, total.to_bytes(4, "little"), written)
        return 0


def engine():
    import wasmtime as w

    config = w.Config()
    config.consume_fuel = True
    config.parallel_compilation = False
    config.wasm_threads = False
    config.wasm_memory64 = False
    config.wasm_multi_memory = False
    config.wasm_exceptions = False
    config.wasm_gc = False
    config.wasm_function_references = False
    config.memory_reservation = MAX_MEMORY
    return w.Engine(config)


def run_guest(wasm: bytes) -> str | None:
    import wasmtime as w

    if len(wasm) > MAX_MODULE or not wasm.startswith(b"\0asm\x01\0\0\0"):
        raise Failure("invalid guest module")
    bridge = Bridge()
    with engine() as runtime, w.Store(runtime) as store, w.Linker(runtime) as linker:
        store.set_limits(memory_size=MAX_MEMORY, memories=1, tables=1, table_elements=65536, instances=1)
        store.set_fuel(FUEL)
        wasi = "wasi_snapshot_preview1"
        for namespace, name, params, results, callback in (
            ("env", "bd_call_v1", 4, 1, bridge.call),
            ("env", "bd_finish_v1", 2, 1, bridge.finish),
            ("env", "bd_skip_v1", 0, 1, bridge.skip),
            (wasi, "proc_exit", 1, 0, bridge.proc_exit),
            (wasi, "fd_write", 4, 1, bridge.fd_write),
        ):
            signature = w.FuncType([w.ValType.i32()] * params, [w.ValType.i32()] * results)
            linker.define_func(namespace, name, signature, callback, access_caller=True)
        with w.Module(runtime, wasm) as module, linker.instantiate_pre(module) as prepared:
            exports = {item.name: item.type for item in module.exports}
            start = exports.get("_start")
            if (not isinstance(exports.get("memory"), w.MemoryType)
                    or not isinstance(start, w.FuncType) or start.params or start.results):
                raise Failure("invalid guest exports")
            try:
                instance = prepared.instantiate(store)
                bridge.started = True
                instance.exports(store)["_start"](store)
            except Exit:
                pass
            except w.Trap as trap:
                if trap.trap_code == w.TrapCode.OUT_OF_FUEL:
                    raise Failure("guest fuel exhausted") from None
                raise Failure("guest trapped") from None
    if bridge.output is None:
        raise Failure("guest did not finish")
    return None if bridge.skipped else bridge.output


def serve(wasm: bytes):
    try:
        output = run_guest(wasm)
    except Failure as error:
        send({"op": "error", "output": str(error)})
    except Exception:
        send({"op": "error", "output": "invalid guest module or message"})
    else:
        send({"op": "skipped" if output is None else "done", "output": output or ""})


def limit_resources():
    for kind, maximum in ((resource.RLIMIT_CPU, 30), (resource.RLIMIT_AS, 1024**3)):
        soft, _ = resource.getrlimit(kind)
        limit = maximum if soft == resource.RLIM_INFINITY else min(soft, maximum)
        resource.setrlimit(kind, (limit, limit))


def main():
    extended = sys.argv[1:] == ["--probe-v2"]
    probe = extended or sys.argv[1:] == ["--probe"]
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import compiler

        if version("wasmtime") != "51.0.0":
            raise Failure("unsupported Wasmtime version")
        if probe:
            with engine():
                ready = compiler.probe(extended=True) if extended else compiler.probe()
                return 0 if ready else 1
        if len(sys.argv) != 1:
            return 1
        request = receive(128 * 1024, {"code", "auto"})
        code = request["code"]
        if not isinstance(code, str) or len(code.encode()) > MAX_CODE or not isinstance(request["auto"], bool):
            raise Failure("invalid compilation request")
        try:
            wasm = compiler.compile_guest(code, request["auto"])
        except ValueError as error:
            diagnostic = str(error).encode()[:MAX_OUTPUT].decode(errors="ignore")
            send({"op": "error", "output": diagnostic})
            return 0
        limit_resources()
    except Exception:
        if probe:
            return 1
        send({"op": "error", "output": "invalid request or compiler unavailable"})
        return 0
    serve(wasm)
    return 0


if __name__ == "__main__":
    sys.exit(main())
