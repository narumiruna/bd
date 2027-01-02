import fcntl
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from itertools import count
from pathlib import Path

SCRIPT = Path(__file__).with_name("bd-export-legacy.py").absolute()
DEVELOPER = {"type": "message", "role": "developer", "content": "old instructions", "images": []}
USER = {"type": "message", "role": "user", "content": "Legacy chat", "images": []}
CHOICE = {"provider": "openai", "model": "gpt-5.4-mini", "thinking": "minimal"}
USAGE = {"input_tokens": 5, "output_tokens": 3, "total_tokens": 8, "input_tokens_details": {"cached_tokens": 2}}
METER = {"provider": "openai", "model": "gpt-5.4-mini", "usage": USAGE}
SELECTION = {"type": "selection", "choice": CHOICE}
SCRIPT_CALL = {"type": "call", "name": "codemode", "call_id": "script",
               "arguments": '{"language":"blood-script","code":"return 1"}'}
SCRIPT_OUTPUT = {"type": "output", "call_id": "script", "output": "1", "status": "ok", "truncated": False}
NOOP = {"type": "checkpoint", "version": 0, "generation": 0, "boundary": 0, "summary": "", "usage": None}


def lines(*entries):
    def record(entry):
        if "state" in entry:
            return json.dumps(entry, ensure_ascii=False, separators=(",", ":")).encode(errors="backslashreplace")
        return json.dumps(entry).encode()

    return b"".join(record(entry) + b"\n" for entry in entries)


def state_pair(call_id, *changes):
    return ({**SCRIPT_CALL, "call_id": call_id},
            {**SCRIPT_OUTPUT, "call_id": call_id, "state": {"version": 1, "changes": list(changes)}})


def write(path, data):
    path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
    path.chmod(0o600)


class LegacyExport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.src = self.home / ".bd"
        self.src.mkdir(mode=0o700)
        self.settings = self.src / "settings.json"
        self.sessions = self.src / "sessions"
        self.sessions.mkdir(mode=0o700)
        self.journal = self.sessions / "q3J9Xk_2mN8vL0aBcD-eFg.jsonl"
        self.dst = self.home / "legacy"
        self.attempt = count()

    def export(self, *, source=None, destination=None, fails=False):
        target = destination or (self.home / f"attempt-{next(self.attempt)}" if fails else self.dst)
        result = subprocess.run(
            [sys.executable, SCRIPT, source or self.src, target], cwd=self.home,
            env={"HOME": str(self.home)}, capture_output=True, text=True, timeout=5, check=False,
        )
        self.assertEqual(result.returncode, 1 if fails else 0, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn("fake-secret", result.stdout + result.stderr)
        if fails:
            self.assertIn("Export failed:", result.stderr)
            self.assertIn("Do not use an incomplete export", result.stderr)
        else:
            self.assertIn("Export complete", result.stdout)
        return result.stderr

    def test_upgrade_legacy_then_downgrade_mixed_and_new_journals(self):
        legacy = {
            "provider": "openrouter", "model": "openai/gpt-oss-120b", "thinking": "high", "approval": "auto",
            "debug": True, "compaction_threshold": 41, "markdown": {"mermaid": "final", "latex": False},
        }
        write(self.settings, legacy)
        write(self.journal, lines(DEVELOPER, USER))
        old = self.home / "old"
        self.export(destination=old)
        self.assertEqual(json.loads((old / "settings.json").read_bytes()), legacy)
        write(self.settings, {**legacy, "enabled_models": ["openai/gpt-5.4-mini"], "model_thinking": {"openai/gpt-5.4-mini": "max"}})
        call = {"type": "call", "name": "read", "call_id": "one", "arguments": '{"path":"example"}'}
        output = {"type": "output", "call_id": "one", "output": "file contents", "status": "ok", "truncated": False}
        picture = {"type": "image_output", "call_id": "two", "output": "image", "image": "data:image/png;base64,AQID"}
        answer = {**USER, "role": "assistant", "content": "done\n完成"}
        checkpoint = {"type": "checkpoint", "version": 1, "generation": 2, "boundary": 2, "summary": "prior", "usage": USAGE}
        usage = {**USAGE, "input_tokens_details": {"cached_tokens": 2, "cache_write_tokens": 1}}
        branch = {"type": "branch", "parent": 8}
        mixed = [
            DEVELOPER, USER, SELECTION, {**call, "meter": METER}, output, {**call, "call_id": "two"}, picture,
            {**answer, "meter": METER}, {**checkpoint, "usage": usage, "meter": METER},
            {"type": "usage", "meter": METER}, USER, branch, {**USER, "literal": True},
        ]
        write(self.journal, lines(*mixed))
        modern = self.sessions / "01900ef0-2275-74a0-b6cd-7a03ad953873.jsonl"
        queue = {"type": "queued", "content": "hold", "follow": False, "skill": False}
        discard = {"type": "discard"}
        write(modern, lines({**DEVELOPER, "choice": CHOICE, "cwd": "/work/app"}, queue, discard, USER, {**answer, "choice": CHOICE}))
        self.export()
        self.assertEqual(json.loads((self.dst / "settings.json").read_bytes()), legacy)
        exported = self.dst / "sessions"
        converted = [json.loads(line) for line in (exported / self.journal.name).read_bytes().splitlines()]
        expected = [DEVELOPER, USER, NOOP, call, output, mixed[5], picture, answer, checkpoint, NOOP, USER, branch, mixed[-1]]
        self.assertEqual(converted, expected)
        self.assertEqual(converted[converted[-2]["parent"]], checkpoint)
        self.assertEqual([json.loads(line) for line in (exported / modern.name).read_bytes().splitlines()],
                         [DEVELOPER, queue, discard, USER, answer])
        self.assertEqual(self.journal.read_bytes(), lines(*mixed))
        self.assertIn("model_thinking", json.loads(self.settings.read_bytes()))
        self.assertEqual([json.loads(line) for line in (old / "sessions" / self.journal.name).read_bytes().splitlines()],
                         [DEVELOPER, USER])
        for path in [self.dst, *self.dst.rglob("*")]:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700 if path.is_dir() else 0o600)

    def test_remove_mcp_selections_but_keep_search_history(self):
        call = {"type": "call", "name": "tool_search", "call_id": "search", "arguments": '{"query":"page"}'}
        output = {"type": "output", "call_id": "search", "output": "get_page", "status": "ok", "truncated": False}
        records = lines(DEVELOPER, USER, {**call, "meter": METER}, {**output, "loaded": ["0123abcd" * 8]})
        write(self.journal, records)
        self.export()
        converted = (self.dst / "sessions" / self.journal.name).read_bytes().splitlines()
        self.assertEqual([json.loads(line) for line in converted], [DEVELOPER, USER, call, output])
        self.assertEqual(self.journal.read_bytes(), records)
        for invalid in ("bad", [None], ["fake-secret"], ["x" * 64], ["0" * 64] * 9):
            write(self.journal, lines(DEVELOPER, USER, call, {**output, "loaded": invalid}))
            self.assertIn("line 4", self.export(fails=True))

    def test_drop_only_saved_script_state_and_warn_once(self):
        direct = {**SCRIPT_CALL, "name": "read", "call_id": "read", "arguments": "{}"}
        read = {**SCRIPT_OUTPUT, "call_id": "read"}
        raw = (r'{"z":["fake-secret",null,true,-0,-9223372036854775808,18446744073709551615,'
               r'9.00719925474099300E+15,1e-10000,0E+10000,1.7976931348623157e308],"a":"🍏\n\u000b\b\f\"\\"}')
        call, output = state_pair("script", {"key": "fake-secret", "value": raw}, {"key": "data", "value": "null"},
                                  {"key": "depth", "value": "[" * 32 + "1." + "0" * 1022 + "]" * 32})
        next_call, deletion = state_pair("delete", {"key": "fake-secret"}, {"key": "data", "value": "false"})
        original = lines(DEVELOPER, USER, direct, call, read, {**output, "truncated": True}, next_call, deletion)
        write(self.journal, original)
        other = self.sessions / "another.jsonl"
        write(other, original)
        warning = self.export()
        self.assertEqual(warning.count("Warning:"), 1)
        self.assertIn("omits saved blood-script state", warning)
        for source in (self.journal, other):
            self.assertEqual(source.read_bytes(), original)
            copy = self.dst / "sessions" / source.name
            self.assertNotIn(b"fake-secret", copy.read_bytes())
            self.assertEqual([json.loads(line) for line in copy.read_bytes().splitlines()], [
                DEVELOPER, USER, direct, call, read, {**SCRIPT_OUTPUT, "truncated": True}, next_call,
                {**SCRIPT_OUTPUT, "call_id": "delete"},
            ])

    def test_no_state_keeps_legacy_call_handling_and_no_warning(self):
        records = [DEVELOPER, USER, {**SCRIPT_CALL, "arguments": "not JSON"}, {**SCRIPT_OUTPUT, "status": "error"}]
        write(self.journal, lines(*records))
        self.assertEqual(self.export(), "")
        copy = self.dst / "sessions" / self.journal.name
        self.assertEqual([json.loads(line) for line in copy.read_bytes().splitlines()], records)

    def reject_state(self, data, line=4):
        write(self.journal, data)
        self.assertIn(f"line {line}:", self.export(fails=True))
        self.assertEqual(self.journal.read_bytes(), data)

    def test_state_requires_a_matching_successful_blood_script_call(self):
        call, result = state_pair("script", {"key": "fake-secret", "value": "true"})
        for args in ("[]", "{}", "not JSON", '{"code":"1","language":"blood"}',
                     '{"language":"blood-script","code":"1","code":"2"}',
                     '{"language":"blood-script","code":"1","extra":null}',
                     '{"language":"blood-script","code":" "}', '{"language":"blood-script","code":false}',
                     r'{"language":"blood-script","code":"a\u0000b"}'):
            with self.subTest(args=args):
                self.reject_state(lines(DEVELOPER, USER, {**call, "arguments": args}, result))
        self.reject_state(lines(DEVELOPER, USER, {**call, "name": "read"}, result))
        self.reject_state(lines(DEVELOPER, USER, {**call, "call_id": " "}, {**result, "call_id": " "}))
        self.reject_state(lines(DEVELOPER, USER, result), 3)
        self.reject_state(lines(DEVELOPER, USER, call, {**result, "call_id": "wrong"}))
        self.reject_state(lines(DEVELOPER, USER, call, result, result), 5)
        self.reject_state(lines(DEVELOPER, USER, call, call, result, SCRIPT_OUTPUT), 5)
        self.reject_state(lines(DEVELOPER, USER, call, call, SCRIPT_OUTPUT, result), 6)
        self.reject_state(lines(DEVELOPER, USER, call, SCRIPT_OUTPUT, {"type": "branch", "parent": 2}, call, result), 7)
        for status in (None, "error", "skipped", "interrupted"):
            self.reject_state(lines(DEVELOPER, USER, call, {**result, "status": status}))
        self.reject_state(lines(DEVELOPER, USER, call, {k: v for k, v in result.items() if k != "status"}))
        self.reject_state(lines(DEVELOPER, USER, call, {**result, "loaded": ["0" * 64]}))
        image = {"type": "image_output", "call_id": "script", "output": "", "image": "data:image/png;base64,AQID"}
        self.reject_state(lines(DEVELOPER, USER, call, {**image, "state": result["state"]}))
        self.reject_state(lines(DEVELOPER, USER, {**call, "state": result["state"]}), 3)

    def test_reject_state_on_interleaved_tool_groups(self):
        first, first_result = state_pair("a", {"key": "key", "value": "1"})
        second, second_result = state_pair("b", {"key": "key", "value": "2"})
        for call_id in ("a", "b", "c"):
            later, later_result = state_pair(call_id, {"key": "key", "value": "3"})
            prefix = lines(DEVELOPER, USER, first, second, first_result, later)
            self.reject_state(prefix + lines(second_result, later_result), 7)
            self.reject_state(prefix + lines({**SCRIPT_OUTPUT, "call_id": "b"}, later_result), 8)

    def test_reject_unknown_malformed_and_duplicate_state_fields(self):
        change = {"key": "fake-secret", "value": "null"}
        delta = {"version": 1, "changes": [change]}
        for bad in (None, 0, [], {}, {"changes": [change]}, {"version": 1}, {**delta, "extra": 0},
                    {**delta, "version": 2}, {**delta, "version": True}, {**delta, "version": 1.0}):
            self.reject_state(lines(DEVELOPER, USER, SCRIPT_CALL, {**SCRIPT_OUTPUT, "state": bad}))
        for changes in (None, {}, [], [None], [{}], [change, {"key": "fake-secret"}], [{"value": "true"}],
                        [{"key": 0}], [{"key": "\ud800"}], [{**change, "field": 1}], [{**change, "value": None}],
                        [{**change, "value": False}], [{**change, "value": {}}]):
            self.reject_state(lines(DEVELOPER, USER, SCRIPT_CALL, {**SCRIPT_OUTPUT, "state": {**delta, "changes": changes}}))
        data = lines(DEVELOPER, USER, SCRIPT_CALL, {**SCRIPT_OUTPUT, "state": delta})
        for field in (b'"state":', b'"version":', b'"key":', b'"value":'):
            self.reject_state(data.replace(field, field + b'null,' + field))

    def test_only_the_state_envelope_requires_compact_ordered_fields(self):
        change = {"key": "data", "value": "123"}
        call, result = state_pair("script", change)
        data = lines(DEVELOPER, USER, call, result)
        for old, new in ((b'"version":1', b'"version": 1'), (b'"data"', br'"\u0064ata"'),
                         (b'"key":"data","value":"123"', b'"value":"123","key":"data"')):
            self.reject_state(data.replace(old, new))
        reordered = {"changes": [change], "version": 1}
        self.reject_state(lines(DEVELOPER, USER, call, {**result, "state": reordered}))
        write(self.journal, data.replace(b'"state":', b' "state" :  '))
        self.assertIn("blood-script state", self.export())

    def test_reject_invalid_noncompact_and_unsupported_saved_json(self):
        for raw in ("", "true ", "[1, 2]", "{}[]", r'"\u0061"', r'"\/"', r'"\u000B"', r'"\ud800"',
                    r'{"a":0,"a":1}', r'{"a":0,"\u0061":1}', "01", "NaN", "Infinity", "-Infinity", "1e999",
                    "18446744073709551616", "-9223372036854775809", "1.7976931348623159e308", "1e-10001", "0e10001",
                    "1." + "0" * 1023, "[" * 33 + "]" * 33):
            with self.subTest(raw=raw[:32]):
                self.reject_state(lines(DEVELOPER, USER, *state_pair("script", {"key": "fake-secret", "value": raw})))

    def test_state_deletion_requires_an_existing_key_on_this_branch(self):
        delete = state_pair("same", {"key": "fake-secret"})
        self.reject_state(lines(DEVELOPER, USER, *delete))
        root = [DEVELOPER, USER, *state_pair("same", {"key": "fake-secret", "value": "null"})]
        self.reject_state(lines(*root, *delete, *delete), 8)
        self.reject_state(lines(*root, {"type": "branch", "parent": 1}, *delete), 7)
        write(self.journal, lines(*root, *delete, {"type": "branch", "parent": 3}, *delete))
        self.assertIn("blood-script state", self.export())

    def test_state_utf16_quotas_follow_the_selected_branch(self):
        def value(n):
            return '"🍏\\n' + "v" * (n - 6) + '"'

        limit = 262144
        root = [DEVELOPER, USER, *state_pair("root", {"key": "🍏", "value": value(limit)},
                                             {"key": "b", "value": value(limit - 1)},
                                             {"key": "c", "value": value(limit - 1)},
                                             {"key": "d", "value": value(limit - 3)})]
        left = [*root, *state_pair("left", {"key": "b"})]
        right = [*left, {"type": "branch", "parent": 3}]
        swap = state_pair("swap", {"key": "e", "value": value(limit - 4)}, {"key": "d"})
        refill = state_pair("refill", {"key": "z", "value": value(limit - 1)})
        original = lines(*right, *swap, {"type": "branch", "parent": 5}, *refill)
        write(self.journal, original)
        self.assertIn("blood-script state", self.export())
        self.assertEqual(self.journal.read_bytes(), original)
        exported = (self.dst / "sessions" / self.journal.name).read_bytes()
        self.assertNotIn(b'"state"', exported)
        self.assertEqual([json.loads(line)["parent"] for line in exported.splitlines() if b'"parent"' in line], [3, 5])
        self.reject_state(lines(*right, *state_pair("over", {"key": "d", "value": value(limit - 2)})), 9)
        self.reject_state(lines(DEVELOPER, USER, *state_pair("over", {"key": "k", "value": value(limit + 1)})))

    def test_reject_ordered_tool_output_without_exposing_or_changing_it(self):
        call = {"type": "call", "name": "codemode", "call_id": "one",
                "arguments": '{"language":"blood-script","code":"return 1"}'}
        image = {"type": "image", "image": "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="}
        text = {"type": "text", "text": "fake-secret"}
        for blocks in ([text, image, text, image], [image]):
            output = "\n".join(block["text"] for block in blocks if block["type"] == "text")
            result = {"type": "block_output", "version": 1, "call_id": "one", "output": output,
                      "blocks": blocks, "status": "error", "truncated": True}
            state = {"version": 1, "changes": [{"key": "fake-secret", "value": "null"}]}
            for record in (result, {**result, "status": "ok", "state": state}):
                original = lines(DEVELOPER, USER, call, record)
                write(self.journal, original)
                self.assertIn("line 4: legacy bd cannot represent ordered tool output blocks", self.export(fails=True))
                self.assertEqual(self.journal.read_bytes(), original)

    def test_no_credentials_or_other_files_even_without_settings(self):
        for name in ("auth.json", "trust.json", "project-trust.json", "mcp.json", "mcp-auth.json", "mcp-trust.json",
                     "debug.log", "keybindings.json", "extra.jsonl"):
            write(self.src / name, {"refresh": "fake-secret"})
        (self.src / "logs").mkdir()
        (self.sessions / "ignored").symlink_to(self.src / "auth.json")
        write(self.journal, lines(DEVELOPER, USER))
        self.export()
        self.assertEqual(list(self.dst.iterdir()), [self.dst / "sessions"])
        self.assertEqual([p.name for p in (self.dst / "sessions").iterdir()], [self.journal.name])
        self.assertEqual(json.loads((self.src / "auth.json").read_bytes()), {"refresh": "fake-secret"})

    def test_clear_local_defaults_and_new_efforts_without_invalid_empty_settings(self):
        self.sessions.rmdir()
        for level in ("minimal", "off", "max"):
            write(self.settings, {"provider": "llama.cpp", "model": "local", "thinking": level, "approval": "auto"})
            path = self.home / level
            self.export(destination=path)
            self.assertEqual(json.loads((path / "settings.json").read_bytes()), {"approval": "auto"})
        for i, prefs in enumerate(({"thinking": "off"}, {"enabled_models": ["openai/test"]}, {"defaultProjectTrust": "never"},
                         {"provider": "llama.cpp", "model": "local"})):
            write(self.settings, prefs)
            path = self.home / str(i)
            self.export(destination=path)
            self.assertFalse((path / "settings.json").exists())

    def test_exclude_codex_imagegen_and_voice_without_source_changes(self):
        keys = self.src / "keybindings.json"
        write(keys, {"codex_voice": "Ctrl+R"})
        original_keys = keys.read_bytes()
        for enabled in (False, True):
            for legacy in ({}, {"debug": False, "approval": "auto"}):
                write(self.settings, {**legacy, "codex_imagegen": enabled})
                original = self.settings.read_bytes()
                path = self.home / f"export-{next(self.attempt)}"
                self.export(destination=path)
                if legacy:
                    self.assertEqual(json.loads((path / "settings.json").read_bytes()), legacy)
                else:
                    self.assertFalse((path / "settings.json").exists())
                self.assertFalse((path / "keybindings.json").exists())
                self.assertEqual(self.settings.read_bytes(), original)
                self.assertEqual(keys.read_bytes(), original_keys)

    def test_reject_bad_settings_without_exposing_data(self):
        for prefs in ({}, {"debug": 1}, {"compaction_threshold": True}, {"approval": "invalid"}, {"thinking": "new"},
                      {"defaultProjectTrust": "sometimes"}, {"defaultProjectTrust": None},
                      {"codex_imagegen": 1}, {"codex_imagegen": None}, {"debug": True, "codex_imagegen": "false"},
                      {"provider": "typesafe", "model": "x"}, {"debug": False, "token": "fake-secret"},
                      {"markdown": {"latex": "false"}}, b'{"approval":"auto","approval":"yolo"}', b'\xff'):
            with self.subTest(prefs=prefs):
                write(self.settings, prefs)
                original = self.settings.read_bytes()
                self.assertIn("settings.json", self.export(fails=True))
                self.assertEqual(self.settings.read_bytes(), original)

    def test_reject_bad_journals_without_source_changes(self):
        write(self.settings, {"approval": "auto"})
        prefix = lines(DEVELOPER, USER)
        for tail in (b"\n", b"{", b"{}", b"[]\n", b'{"type":"discard","type":"discard"}\n',
                     lines({"type": "other"}), lines({"type": "usage"}), lines({"type": "selection", "choice": "bad"}),
                     lines({"type": "branch", "parent": 2}), lines({"type": "branch", "parent": False}),
                     lines({"type": "output", "call_id": "id", "output": "bad"}), lines({"type": "call"}),
                     lines({**USER, "access_token": "fake-secret"}), lines({**USER, "images": ["bad"]})):
            with self.subTest(tail=tail):
                write(self.journal, prefix + tail)
                self.assertIn("line 3", self.export(fails=True))
                self.assertEqual(self.journal.read_bytes(), prefix + tail)
        for journal in (b"", lines(DEVELOPER), lines(USER, USER), lines(DEVELOPER, SELECTION), prefix[:-1]):
            write(self.journal, journal)
            self.export(fails=True)

    def test_interrupted_export_requires_new_destination(self):
        write(self.settings, {"approval": "auto"})
        write(self.journal, lines(DEVELOPER, USER) + b"{")
        self.assertIn("line 3", self.export(destination=self.dst, fails=True))
        self.assertEqual(stat.S_IMODE(self.dst.stat().st_mode), 0o700)
        partial = self.dst / "settings.json"
        snapshot = partial.read_bytes()
        write(self.settings, {"approval": "yolo"})
        write(self.journal, lines(DEVELOPER, USER))
        self.assertIn("does not exist", self.export(destination=self.dst, fails=True))
        self.assertEqual(partial.read_bytes(), snapshot)
        self.export(destination=self.home / "retry")

    def test_reject_existing_same_nested_and_symlinked_destinations(self):
        self.dst.mkdir(mode=0o700)
        marker = self.dst / "auth.json"
        write(marker, b"fake-secret")
        link = self.home / "link"
        link.symlink_to(self.dst)
        for path in (self.src, self.sessions / "nested", self.src / "nested", self.dst, link, link / "new"):
            self.export(destination=path, fails=True)
        self.assertEqual(marker.read_bytes(), b"fake-secret")
        self.assertEqual(list(self.dst.iterdir()), [marker])
        self.assertEqual(list(self.src.iterdir()), [self.sessions])
        self.assertFalse(list(self.sessions.iterdir()))

    def test_refuse_links_special_files_and_untrusted_modes(self):
        alias = self.home / "alias"
        alias.symlink_to(self.home)
        self.export(source=alias / ".bd", fails=True)
        self.export(source=alias, fails=True)
        self.sessions.rmdir()
        self.sessions.symlink_to(self.home)
        self.export(fails=True)
        self.sessions.unlink()
        self.sessions.mkdir(mode=0o700)
        for path in (self.src, self.sessions):
            path.chmod(0o750)
            self.export(fails=True)
            path.chmod(0o700)
        auth = self.src / "auth.json"
        write(auth, b"fake-secret")
        for path in (self.settings, self.journal):
            path.symlink_to(auth)
            self.export(fails=True)
            path.unlink()
            path.hardlink_to(auth)
            self.assertIn("hard links", self.export(fails=True))
            path.unlink()
            os.mkfifo(path, 0o600)
            self.export(fails=True)
            path.unlink()
            write(path, {"debug": True} if path == self.settings else lines(DEVELOPER, USER))
            path.chmod(0o640)
            self.assertIn("0600", self.export(fails=True))
            path.unlink()
        self.assertEqual(auth.read_bytes(), b"fake-secret")

    def test_daemon_lock_and_lineage_must_not_be_bypassed_on_downgrade(self):
        write(self.journal, lines(DEVELOPER, USER))
        original = self.journal.read_bytes()
        lease = self.src / "daemon.lock"
        write(lease, b"")
        with lease.open() as fd:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertIn("storage busy", self.export(fails=True))
        socket = self.src / "daemon.sock"
        socket.symlink_to(self.journal)
        self.assertIn("stop the daemon", self.export(fails=True))
        socket.unlink()
        for name in ("agents", "recovery"):
            folder = self.src / name
            folder.mkdir(mode=0o700)
            metadata = folder / "root.json"
            write(metadata, b"fake-secret")
            self.assertIn("use a pre-daemon backup", self.export(fails=True))
            self.assertEqual(metadata.read_bytes(), b"fake-secret")
            metadata.unlink()
        self.export()
        self.assertEqual(original, self.journal.read_bytes())
        self.assertEqual([json.loads(line) for line in (self.dst / "sessions" / self.journal.name).read_bytes().splitlines()],
                         [DEVELOPER, USER])
        self.assertFalse((self.dst / "daemon.lock").exists())

    def test_busy_and_oversized_storage(self):
        write(self.journal, lines(DEVELOPER, USER))
        for path in (self.src, self.sessions, self.journal):
            fd = os.open(path, os.O_RDONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertIn("busy", self.export(fails=True))
            finally:
                os.close(fd)
        for path, limit in ((self.journal, 64 << 20), (self.settings, 1 << 20)):
            write(path, b"{}")
            os.truncate(path, limit + 1)
            self.assertIn("oversized", self.export(fails=True))
            path.unlink()


if __name__ == "__main__":
    unittest.main()
