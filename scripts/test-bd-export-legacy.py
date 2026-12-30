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
NOOP = {"type": "checkpoint", "version": 0, "generation": 0, "boundary": 0, "summary": "", "usage": None}


def lines(*entries):
    return b"".join(json.dumps(entry).encode() + b"\n" for entry in entries)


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
