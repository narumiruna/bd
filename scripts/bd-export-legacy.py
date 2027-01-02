import argparse
import base64
import fcntl
import json
import math
import os
import re
import stat
import sys
from collections import Counter, deque
from contextlib import ExitStack, contextmanager
from pathlib import Path

SETTINGS_LIMIT = 1024 * 1024
SESSION_LIMIT = 64 * SETTINGS_LIMIT
VALUE_UNITS = 262144
BRANCH_UNITS = 1048576
READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY
EFFORTS = ("off", "minimal", "low", "medium", "high", "xhigh", "max")
PROVIDERS = {
    "amazon-bedrock", "ant-ling", "anthropic", "azure", "baseten", "cerebras", "cloudflare-ai-gateway",
    "cloudflare-workers-ai", "deepseek", "fireworks", "github-copilot", "google", "google-ai-ultra",
    "google-vertex", "groq", "huggingface", "kimi-coding", "llama.cpp", "meta", "minimax", "minimax-cn",
    "mistral", "moonshotai", "moonshotai-cn", "nvidia", "openai", "openai-codex", "opencode", "opencode-go",
    "openrouter", "qwen-token-plan", "qwen-token-plan-cn", "qwen-token-plan-individual",
    "qwen-token-plan-individual-cn", "radius", "together", "vercel-ai-gateway", "xai", "xiaomi",
    "xiaomi-token-plan-ams", "xiaomi-token-plan-cn", "xiaomi-token-plan-sgp", "zai", "zai-coding-cn",
}
NOOP = {"type": "checkpoint", "version": 0, "generation": 0, "boundary": 0, "summary": "", "usage": None}


def require(ok, message="invalid record fields"):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON field")
    return obj


def decode(data):
    try:
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("invalid UTF-8 JSON") from None
    require(isinstance(obj, dict), "expected a JSON object")
    return obj


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def fields(obj, required, **optional):
    require(required.keys() <= obj.keys(), "missing required field")
    schema = required | optional
    for key, value in obj.items():
        require(key in schema, "unexpected field")
        require(isinstance(value, schema[key]), "invalid field type")
        if value is not None and schema[key] in (int, int | None):
            require(type(value) is int and 0 <= value < 2**64, "expected an unsigned integer")


def settings(data):
    obj = decode(data)
    fields(obj, {}, provider=str, model=str, approval=str, compaction_threshold=int, debug=bool, codex_imagegen=bool,
           thinking=str | None, markdown=dict, enabled_models=list, model_thinking=dict, defaultProjectTrust=str)
    imagegen = obj.pop("codex_imagegen", None)
    trust = obj.pop("defaultProjectTrust", None)
    require(trust in (None, "ask", "always", "never"), "invalid default project trust")
    require(obj.get("approval", "yolo") in ("auto", "yolo"), "invalid approval")
    require(obj.get("compaction_threshold", 60) <= 100, "invalid compaction threshold")
    markdown = obj.get("markdown", {})
    fields(markdown, {}, mermaid=str, latex=bool)
    require(markdown.get("mermaid", "streaming") in ("streaming", "final", "off"), "invalid mermaid mode")
    scope = obj.pop("enabled_models", [])
    overrides = obj.pop("model_thinking", {})
    require(all(isinstance(item, str) for item in scope), "invalid enabled_models")
    require(all(level in EFFORTS for level in overrides.values()), "invalid model_thinking")
    provider = obj.get("provider", "")
    model = obj.get("model", "")
    if provider or model:
        require(provider in PROVIDERS and model.strip(), "invalid provider or model")
    if provider == "llama.cpp":
        del obj["provider"], obj["model"]
    level = obj.get("thinking")
    require(level is None or level in EFFORTS, "invalid thinking level")
    if level in ("off", "minimal", "max"):
        del obj["thinking"]
    preferences = obj.keys() & {"approval", "debug", "compaction_threshold", "markdown"}
    if obj.get("provider") or obj.get("thinking") or preferences:
        return encode(obj)
    require(provider or scope or overrides or level or trust or imagegen is not None, "empty settings")
    return None


def usage(obj):
    if obj is not None:
        fields(obj, {"input_tokens": int, "output_tokens": int}, total_tokens=int | None,
               input_tokens_details=dict | None)
        details = obj.get("input_tokens_details")
        if details is not None:
            fields(details, {}, cached_tokens=int | None, cache_write_tokens=int | None)
            details.pop("cache_write_tokens", None)


def image(url):
    require(isinstance(url, str), "invalid image")
    header, sep, content = url.partition(",")
    formats = ("data:image/png;base64", "data:image/jpeg;base64", "data:image/webp;base64", "data:image/gif;base64")
    require(sep and header in formats, "invalid image URL")
    base64.b64decode(content, validate=True)


def script_call(call):
    require(call["name"] == "codemode" and call["call_id"].strip(), "expected a blood-script call")
    args = decode(call["arguments"].encode("utf-8"))
    fields(args, {"language": str, "code": str})
    code = args["code"]
    require(args["language"] == "blood-script" and code.strip() and "\0" not in code
            and len(code.encode("utf-8")) <= 8 * 1024 * 1024, "invalid blood-script call")


class NumberToken(str):
    pass


def compact(value, depth=0):
    if isinstance(value, NumberToken):
        require(len(value) <= 1024)
        base, _, exponent = value.lower().partition("e")
        if exponent or "." in base:
            require(abs(int(exponent or "0")) <= 10000 and math.isfinite(float(value)))
        else:
            require(-(2**63) <= int(value) < 2**64)
        return value
    if isinstance(value, (dict, list)):
        require(depth < 32)
        if isinstance(value, list):
            return "[" + ",".join(compact(item, depth + 1) for item in value) + "]"
        pairs = (json.dumps(key, ensure_ascii=False) + ":" + compact(item, depth + 1) for key, item in value.items())
        return "{" + ",".join(pairs) + "}"
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def units(text):
    return len(text.encode("utf-16-le")) // 2


def state_sizes(delta, line):
    fields(delta, {"version": int, "changes": list})
    require(tuple(delta) == ("version", "changes") and delta["version"] == 1 and delta["changes"],
            "invalid blood-script state delta")
    sizes = {}
    added = deleted = 0
    for change in delta["changes"]:
        require(isinstance(change, dict), "invalid blood-script state change")
        fields(change, {"key": str}, value=str)
        require(next(iter(change)) == "key", "invalid blood-script state field order")
        key = change["key"]
        require(key not in sizes, "duplicate blood-script state key")
        key_units = units(key)
        if "value" not in change:
            deleted += key_units
            require(deleted <= BRANCH_UNITS, "oversized blood-script state deletion")
            sizes[key] = 0
            continue
        raw = change["value"]
        value_units = units(raw)
        require(value_units <= VALUE_UNITS, "oversized blood-script state value")
        added += key_units + value_units
        require(added <= BRANCH_UNITS, "oversized blood-script state delta")
        try:
            value = json.loads(raw, object_pairs_hook=unique, parse_int=NumberToken, parse_float=NumberToken)
            require(compact(value) == raw)
        except (ValueError, RecursionError):
            raise ValueError("invalid blood-script state value") from None
        sizes[key] = key_units + value_units
    require(encode(delta)[:-1] in line, "noncompact blood-script state delta")
    return sizes


def check_branch_quotas(children):
    sizes = {}
    total = 0
    stack = [(0, {})]
    while stack:
        line, changes = stack.pop()
        for key, size in changes.items():
            previous = sizes.pop(key, 0)
            if size:
                sizes[key] = size
            elif line is not None:
                require(previous, f"line {line}: deletion of a missing blood-script state key")
            total += size - previous
            changes[key] = previous
        if line is not None:
            require(total <= BRANCH_UNITS, f"line {line}: blood-script branch state exceeds quota")
            stack.append((None, changes))
            stack.extend(children.get(line, ()))


def entry(obj, index, pending):
    tag = obj.pop("type", None)
    role = obj.get("role")
    if index == 0:
        require(tag == "message" and role == "developer", "expected initial developer message")
    if index == 1:
        peer = role == "assistant" and obj.get("peer") is True
        require(tag == "queued" or (tag == "message" and (role == "user" or peer)), "expected initial input")
    if tag == "selection":
        fields(obj, {"choice": dict})
    elif tag == "usage":
        fields(obj, {"meter": dict})
    if tag in ("message", "call", "checkpoint", "selection", "usage"):
        choice = obj.pop("choice", None)
        meter = obj.pop("meter", None)
        if choice is not None:
            require(isinstance(choice, dict))
            fields(choice, {}, provider=str, model=str, thinking=str | None)
            require(choice.get("thinking") is None or choice["thinking"] in EFFORTS)
        if meter is not None:
            require(isinstance(meter, dict))
            fields(meter, {}, provider=str, model=str, usage=dict | None)
            usage(meter.get("usage"))
        if tag in ("selection", "usage"):
            return NOOP
    if tag == "message":
        fields(obj, {"role": str, "content": str, "images": list}, skill_command=str | None,
               attachment_at=int | None, peer=bool | None, literal=bool | None, cwd=str | None)
        obj.pop("cwd", None)
        require(not pending and role in ("developer", "user", "assistant"), "invalid message or unfinished tool group")
        for url in obj["images"]:
            image(url)
    elif tag == "call":
        fields(obj, {"call_id": str, "name": str, "arguments": str})
        pending.append(obj)
    elif tag == "block_output":
        raise ValueError("legacy bd cannot represent ordered tool output blocks; keep the original journal and use the newer bd")
    elif tag in ("output", "image_output"):
        if tag == "output":
            fields(obj, {"call_id": str, "output": str}, status=str | None, truncated=bool, loaded=list, state=dict)
            loaded = obj.pop("loaded", [])
            require(len(loaded) <= 8 and all(isinstance(key, str) and re.fullmatch("[0-9a-f]{64}", key) for key in loaded),
                    "invalid MCP tool selections")
            require(obj.get("status") in (None, "ok", "error", "skipped", "interrupted"), "invalid tool status")
            if "state" in obj:
                require(obj.get("status") == "ok" and not loaded, "invalid blood-script state result")
        else:
            fields(obj, {"call_id": str, "output": str, "image": str})
            image(obj["image"])
        require(pending and pending[0]["call_id"] == obj["call_id"], "unmatched tool result")
        call = pending.popleft()
        if "state" in obj:
            script_call(call)
    elif tag == "checkpoint":
        fields(obj, {"version": int, "generation": int, "boundary": int, "summary": str}, usage=dict | None)
        usage(obj.get("usage"))
    elif tag == "branch":
        fields(obj, {"parent": int})
        require(not pending and obj["parent"] < index, "invalid branch parent or unfinished tool group")
    elif tag == "queued":
        fields(obj, {"content": str, "follow": bool}, skill=bool | None)
    elif tag == "discard":
        fields(obj, {})
    else:
        raise ValueError("unknown journal entry type")
    return {"type": tag, **obj}


def journal(source, target):
    pending = deque()
    call_ids = Counter()
    results_started = False
    tips = []
    children = {}
    tip = 0
    count = 0
    for count, line in enumerate(source, 1):
        try:
            require(line.endswith(b"\n"), "incomplete final line")
            obj = entry(decode(line), count - 1, pending)
            if obj["type"] == "call":
                if len(pending) == 1:
                    call_ids.clear()
                    results_started = False
                if results_started:
                    call_ids.clear()
                else:
                    call_ids[obj["call_id"]] += 1
            elif obj["type"] in ("output", "image_output"):
                results_started = True
            if obj["type"] == "branch":
                tip = tips[obj["parent"]]
            elif "state" in obj:
                require(call_ids[obj["call_id"]] == 1, "ambiguous blood-script call group")
                require(tip is not None, "state on a branch with an unfinished tool group")
                changes = state_sizes(obj.pop("state"), line)
                children.setdefault(tip, []).append((count, changes))
                tip = count
            tips.append(None if pending else tip)
            record = encode(obj)
            require(target.tell() + len(record) <= SESSION_LIMIT, "export would exceed 64 MiB")
            target.write(record)
        except ValueError as error:
            raise ValueError(f"line {count}: {error}") from None
    require(count >= 2, "incomplete journal")
    check_branch_quotas(children)
    return bool(children)


@contextmanager
def directory(path, parent=None):
    with ExitStack() as stack:
        fd = parent
        for part in Path(path).parts or (".",):
            fd = os.open(part, READ | os.O_DIRECTORY, dir_fd=fd)
            stack.callback(os.close, fd)
        yield fd


def private(fd, mode):
    info = os.fstat(fd)
    require(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == mode,
            f"must be owned by the current user with mode {mode:04o}")
    if mode == 0o600:
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "expected a regular file without hard links")
    return info


def lock(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        raise ValueError("storage busy; stop bd before exporting") from None


def exists(parent, name):
    try:
        os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


def copy_file(source, target, name):
    dropped = False
    limit = SETTINGS_LIMIT if name == "settings.json" else SESSION_LIMIT
    try:
        before = os.stat(name, dir_fd=source, follow_symlinks=False)
        require(stat.S_ISREG(before.st_mode), "expected a regular file, not a link or special file")
        with os.fdopen(os.open(name, READ, dir_fd=source), "rb") as src:
            info = private(src.fileno(), 0o600)
            require(os.path.samestat(before, info), "source file changed; retry with bd stopped")
            lock(src)
            require(0 < info.st_size <= limit, "empty or oversized file")
            if name == "settings.json":
                data = settings(src.read(limit + 1))
                if data is None:
                    return False
                require(len(data) <= limit, "settings export would exceed 1 MiB")
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
            with os.fdopen(os.open(name, flags, 0o600, dir_fd=target), "wb") as dst:
                private(dst.fileno(), 0o600)
                if name == "settings.json":
                    dst.write(data)
                else:
                    dropped = journal(src, dst)
                require(src.tell() == info.st_size and os.fstat(src.fileno()).st_ctime_ns == info.st_ctime_ns,
                        "file changed; stop bd before exporting")
                dst.flush()
                os.fsync(dst.fileno())
        return dropped
    except (OSError, ValueError) as error:
        raise ValueError(f"{name!r}: {error}") from None


def copy_storage(source, target):
    dropped = False
    if exists(source, "settings.json"):
        copy_file(source, target, "settings.json")
    if exists(source, "sessions"):
        with directory("sessions", source) as sessions:
            private(sessions, 0o700)
            lock(sessions)
            os.mkdir("sessions", 0o700, dir_fd=target)
            with directory("sessions", target) as output:
                private(output, 0o700)
                for name in os.listdir(sessions):
                    if name.endswith(".jsonl"):
                        dropped |= copy_file(sessions, output, name)
                os.fsync(output)
    return dropped


def check_destination(root, parent):
    with ExitStack() as stack:
        fd = parent
        while True:
            here = os.fstat(fd)
            require(not os.path.samestat(root, here), "choose a destination outside the source directory")
            fd = stack.enter_context(directory("..", fd))
            if os.path.samestat(here, os.fstat(fd)):
                return


def check_legacy_source(source, lease):
    require(not exists(source, "daemon.sock"), "stop the daemon before exporting")
    if lease is not None:
        current = os.stat("daemon.lock", dir_fd=source, follow_symlinks=False)
        require(os.path.samestat(lease, current), "daemon lock changed; retry with bd stopped")
    else:
        require(not exists(source, "daemon.lock"), "daemon started during export")
    for name in ("agents", "recovery"):
        if exists(source, name):
            with directory(name, source) as folder:
                private(folder, 0o700)
                require(not os.listdir(folder),
                        "legacy bd cannot preserve agent permissions or recovery guards; use a pre-daemon backup")


def export(source_path, destination):
    with directory(source_path) as source, directory(destination.parent) as parent, ExitStack() as stack:
        root = private(source, 0o700)
        lock(source)
        lease = None
        if exists(source, "daemon.lock"):
            fd = os.open("daemon.lock", READ, dir_fd=source)
            stack.callback(os.close, fd)
            lease = private(fd, 0o600)
            lock(fd)
        check_legacy_source(source, lease)
        require(destination.name not in ("", "..") and not exists(parent, destination.name),
                "choose a new destination directory that does not exist")
        check_destination(root, parent)
        os.mkdir(destination.name, 0o700, dir_fd=parent)
        with directory(destination.name, parent) as target:
            created = private(target, 0o700)
            require(not os.listdir(target), "destination directory is no longer empty")
            dropped = copy_storage(source, target)
            check_legacy_source(source, lease)
            os.fsync(target)
            current = os.stat(destination.name, dir_fd=parent, follow_symlinks=False)
            require(os.path.samestat(created, current), "destination directory changed")
            return dropped


def main():
    parser = argparse.ArgumentParser(
        description="Stop bd, then export settings and conversations for legacy bd without credentials."
    )
    parser.add_argument("source", type=Path, metavar="SOURCE_DIR")
    parser.add_argument("destination", type=Path, metavar="DESTINATION_DIR")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        dropped = export(args.source, args.destination)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Export failed: {error}\nDo not use an incomplete export. Retry with a new directory.\n")
    if dropped:
        print("Warning: This export omits saved blood-script state. Legacy bd cannot restore it.", file=sys.stderr)
    print("Export complete. Conversations are private plaintext. Sign in again in legacy bd.")


if __name__ == "__main__":
    main()
