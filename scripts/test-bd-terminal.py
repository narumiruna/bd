import json
import os
import runpy
import select
import signal
import subprocess
import tempfile
import termios
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID


BIN = Path(__file__).resolve().parents[1] / 'bin'
FIXTURE = BIN / 'bd-daemon-fixture'
Terminal = runpy.run_path(str(Path(__file__).with_name('bd-smoke.py')))['Terminal']
foreground = runpy.run_path(str(Path(__file__).with_name('test-bd-daemon.py')))['foreground']
TIMEOUT = 12


class Fixture:
    def __init__(self, home):
        self.home = home
        self.options = dict(cwd=home, env={'HOME': str(home), 'TERM': 'xterm-256color'})
        self.root = home / '.bd'
        self.socket = self.root / 'daemon.sock'
        self.note = home / 'note'
        self.note.write_bytes(b'old')
        (home / 'fixture').write_bytes(b'offline')
        self.root.mkdir(mode=0o700)
        settings = self.root / 'settings.json'
        settings.touch(mode=0o600)
        settings.write_text('{"provider":"openai","model":"gpt-5.4-mini"}')

    def check_alive(self):
        assert self.server.poll() is None, f'fixture server exited: {self.server.returncode}'

    @contextmanager
    def serve(self, crash=False):
        mode = 'serve-managed' if crash else 'serve'
        with subprocess.Popen([FIXTURE, mode], **self.options, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, bufsize=0, start_new_session=True) as self.server:
            try:
                self.loaded()
                yield
                if crash:
                    assert self.server.poll() == -signal.SIGKILL and self.socket.is_socket()
                    return
                self.check_alive()
                result = subprocess.run([BIN / 'bd', 'daemon', 'stop'], **self.options,
                                        stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT)
                assert result.returncode == 0 and b'daemon stopped' in result.stdout, result
                extra, _ = self.server.communicate(timeout=TIMEOUT)
                assert self.server.returncode == 0, self.server.returncode
                assert extra == b'', f'unexpected model calls: {extra!r}'
                assert not os.path.lexists(self.socket)
                guards = list((self.root / 'recovery').glob('*.json'))
                assert not guards, guards
            finally:
                if self.server.poll() is None:
                    self.server.kill()

    def loaded(self, *expected):
        deadline = time.monotonic() + TIMEOUT
        result = None
        while time.monotonic() < deadline:
            self.check_alive()
            if self.socket.is_socket():
                result = subprocess.run([FIXTURE, 'ls'], **self.options, stdin=subprocess.DEVNULL,
                                        capture_output=True, text=True, timeout=deadline - time.monotonic())
                if result.returncode == 0 and result.stdout.splitlines() == list(expected):
                    return
            try:
                self.server.wait(timeout=0.03)
            except subprocess.TimeoutExpired:
                pass
        raise AssertionError(f'expected loaded sessions {expected}, got {result}')

    def turns(self, expected):
        deadline = time.monotonic() + TIMEOUT
        data = b''
        while data != expected:
            self.check_alive()
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.server.stdout], [], [], remaining)[0]:
                raise AssertionError(f'expected {expected!r}, got {data!r}')
            part = os.read(self.server.stdout.fileno(), 4096)
            data += part
            assert part and expected.startswith(data), (expected, data)

    @contextmanager
    def client(self, session=None, prompt=None, binary=FIXTURE):
        if binary == FIXTURE:
            self.check_alive()
            assert self.socket.is_socket()
        args = [binary, '--no-mcp', '-na']
        if session:
            args.extend(['-r', session])
        if prompt:
            args.extend(['-p', prompt])
        tty = Terminal(self.home)
        try:
            tty.proc = subprocess.Popen(args, **self.options, stdin=tty.slave, stdout=tty.slave,
                                        stderr=tty.slave, start_new_session=True)
            yield tty
        finally:
            tty.cleanup()


def header(tty, role, session=None, activity='idle', size='110x24', name='root'):
    status = f'{name} | {role} | {activity}'
    dimensions = f'Size: {size}'
    tty.chat_frame('Session: ', status, dimensions, timeout=TIMEOUT)
    rows = tty.screen.display
    if session is None:
        session = rows[0].removeprefix('Session: ')
        parsed = UUID(session)
        assert str(parsed) == session and parsed.version == 7, rows
    assert rows[:3] == [f'Session: {session}', status, dimensions], rows
    assert not termios.tcgetattr(tty.slave)[3] & termios.ICANON
    return session


def leave(tty, keys):
    assert tty.proc.poll() is None
    tty.send(keys)
    tty.expect('\x1b[?1049l', raw=True, timeout=TIMEOUT)
    code = tty.proc.wait(timeout=TIMEOUT)
    assert code == 0, (code, tty.transcript[-1000:])
    assert termios.tcgetattr(tty.slave) == tty.before


def check_ownership(fixture):
    session = '017f22e2-79b0-7cc3-98c4-dc0c0c07398f'
    sessions = fixture.root / 'sessions'
    sessions.mkdir(mode=0o700)
    journal = sessions / f'{session}.jsonl'
    journal.touch(mode=0o600)
    rows = [
        dict(type='message', role='developer', content='instructions', images=[], cwd=str(fixture.home)),
        dict(type='message', role='user', content='question', images=[]),
        dict(type='message', role='assistant', content='legacy answer', images=[]),
    ]
    journal.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    before = journal.read_bytes()
    with fixture.client(session, binary=BIN / 'bd') as legacy:
        legacy.chat_frame('legacy answer', timeout=TIMEOUT)
        conflict = subprocess.run([FIXTURE, 'serve'], **fixture.options, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=TIMEOUT)
        assert conflict.returncode == 1 and not os.path.lexists(fixture.socket), conflict
        assert not (fixture.root / 'agents').exists()
        with foreground(fixture.home) as history:
            try:
                read = subprocess.run([BIN / 'bd', 'watch', session], **fixture.options,
                                      stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT, check=True)
                assert b'assistant: legacy answer' in read.stdout
            finally:
                history.terminate()
                try:
                    assert history.wait(timeout=TIMEOUT) == 0
                except subprocess.TimeoutExpired:
                    history.kill()
                    raise
        leave(legacy, b'\x04')
    assert journal.read_bytes() == before
    with fixture.serve():
        with fixture.client(session, binary=BIN / 'bd') as blocked:
            blocked.expect('cannot safely open daemon-managed data', raw=True, timeout=TIMEOUT)
            assert blocked.proc.wait(timeout=TIMEOUT) == 1
            assert termios.tcgetattr(blocked.slave) == blocked.before
        with fixture.client(session) as owner:
            header(owner, 'controller', session)
            owner.chat_frame('assistant: legacy answer', timeout=TIMEOUT)
            leave(owner, b'\x04')
    with fixture.client(session, binary=BIN / 'bd') as retired:
        retired.expect('cannot safely open daemon-managed data', raw=True, timeout=TIMEOUT)
        assert retired.proc.wait(timeout=TIMEOUT) == 1
    assert journal.read_bytes() == before


def detached_run(fixture):
    with fixture.client() as first:
        session = header(first, 'controller')
        path = fixture.root / 'sessions' / f'{session}.jsonl'
        with fixture.client(session) as second:
            header(second, 'observer', session)
            first.chat_frame(f'Live: {fixture.home}', 'openai/gpt-5.4-mini', timeout=TIMEOUT)
            first.send('/control release\r')
            header(first, 'observer', session)
            first.send('/control claim\r')
            header(first, 'controller', session)
            first.send('/settings threshold 43\r')
            for tty in (first, second):
                tty.chat_frame('threshold 43%', timeout=TIMEOUT)
            first.send('/reload\r')
            clients = [(first, 'controller', 'private-alpha'), (second, 'observer', 'private-beta')]
            for tty, role, draft in clients:
                termios.tcsetwinsize(tty.slave, (18, 90))
                header(tty, role, session, size='90x18')
                tty.send(draft)
            for tty, _, draft in clients:
                tty.chat_frame(draft, timeout=TIMEOUT)
                assert draft in tty.screen.display[-1]
            assert 'private-beta' not in first.screen.text and 'private-alpha' not in second.screen.text
            for tty, _, draft in clients:
                tty.send(b'\x15')
                tty.chat_frame('Ask bd to work on this project', timeout=TIMEOUT)
                assert draft not in tty.screen.text
            first.send(b'update note\r')
            for tty, role, _ in clients:
                header(tty, role, session, 'running', '90x18')
            fixture.turns(b'turn 1\n')
            fixture.loaded(f'{session} running 2')
            prefix = path.read_bytes()
            assert prefix.endswith(b'\n')
            records = list(map(json.loads, prefix.splitlines()))
            assert [r['role'] for r in records] == ['developer', 'user']
            assert records[1]['content'] == 'update note'
            assert fixture.note.read_bytes() == b'old'
            leave(first, b'/detach\r')
            leave(second, b'/detach\r')
            assert b'private-beta' not in first.transcript and b'private-alpha' not in second.transcript

    fixture.loaded(f'{session} running 0')
    fixture.server.send_signal(signal.SIGTERM)
    stop = subprocess.run([BIN / 'bd', 'daemon', 'stop'], **fixture.options,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TIMEOUT)
    assert stop.returncode == 1 and 'refused shutdown' in stop.stderr and session in stop.stderr, stop
    fixture.loaded(f'{session} running 0')
    assert path.read_bytes() == prefix
    assert not select.select([fixture.server.stdout], [], [], 0)[0]
    fixture.server.stdin.write(b'1')
    fixture.turns(b'turn 2\nturn 3\n')
    fixture.loaded(f'{session} idle 0')
    journal = path.read_bytes()
    assert journal.startswith(prefix) and journal.endswith(b'\n')
    assert b'private-alpha' not in journal and b'private-beta' not in journal
    records = list(map(json.loads, journal.splitlines()))
    assert [r['type'] for r in records] == ['message', 'message', 'call', 'output', 'call', 'output', 'message']
    assert [records[i]['name'] for i in (2, 4)] == ['read', 'edit']
    assert records[-1]['role'] == 'assistant' and records[-1]['content'] == 'Updated.'
    assert fixture.note.read_bytes() == b'new'
    return session, path, journal


def fork_and_restore(fixture, session):
    with fixture.client(session) as first:
        header(first, 'controller', session)
        with subprocess.Popen([FIXTURE, 'watch', session], **fixture.options, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, start_new_session=True) as watch:
            try:
                fixture.loaded(f'{session} idle 2')
                first.send('/fork 1\r')
                first.chat_frame('update note', 'root | controller | idle', timeout=TIMEOUT)
                output, _ = watch.communicate(timeout=TIMEOUT)
                assert watch.returncode == 0 and output.count(b'assistant: Updated.') == 1, output
            finally:
                if watch.poll() is None:
                    watch.kill()
        new = header(first, 'controller')
        assert new != session and 'update note' in first.screen.display[-1]
        assert not (fixture.root / 'sessions' / f'{new}.jsonl').exists()
        first.send(b'\x15')
        first.send(f'/resume {session}\r')
        first.chat_frame('assistant: Updated.', timeout=TIMEOUT)
        header(first, 'controller', session)
        leave(first, b'\x04')


def busy_child(fixture):
    with fixture.client() as first:
        root = header(first, 'controller')
        first.send('/agent new Bob\r')
        child = header(first, 'controller', name='Bob')
        with fixture.client(child) as other:
            header(other, 'observer', child, name='Bob')
            other.send('/control\r')
            other.chat_frame('Another client controls this tree.', timeout=TIMEOUT)
            other.send('/control claim\r')
            other.chat_frame('Request rejected:', timeout=TIMEOUT)
            other.send(b'\x15')
            first.send('child work\r')
            fixture.turns(b'turn 1\n')
            header(other, 'observer', child, 'running', name='Bob')
            first.send('/agent use /root\r')
            header(first, 'controller', root)
            first.send('/new\r')
            first.chat_frame('Session: ', 'root | controller | idle', timeout=TIMEOUT)
            deadline = time.monotonic() + TIMEOUT
            while first.screen.display[0] == 'Session: ' + root and time.monotonic() < deadline:
                first.read(0.05)
            fresh = header(first, 'controller')
            assert fresh not in (root, child)
            header(other, 'observer', child, 'running', name='Bob')
            leave(first, b'/detach\r')
            other.chat_frame('No controller', timeout=TIMEOUT)
            other.send('/control claim\r')
            header(other, 'controller', child, 'running', name='Bob')
            other.send(b'\x1b')
            header(other, 'controller', child, 'idle', name='Bob')
            other.send('@root original tree\r')
            fixture.turns(b'turn 1\n')
            other.send('/agent use root\r')
            header(other, 'controller', root, 'running')
            other.send(b'\x1b')
            header(other, 'controller', root, 'idle')
            leave(other, b'\x04')
    journals = fixture.root / 'sessions'
    for sid, prompt in ((child, 'child work'), (root, 'original tree')):
        rows = list(map(json.loads, (journals / f'{sid}.jsonl').read_bytes().splitlines()))
        assert [row['role'] for row in rows] == ['developer', 'user', 'developer']
        assert rows[1]['content'] == prompt
    assert not (journals / f'{fresh}.jsonl').exists()


def approval_handoff(fixture):
    settings = fixture.root / 'settings.json'
    settings.write_text(json.dumps({**json.loads(settings.read_text()), 'codex_imagegen': True}))
    auth = fixture.root / 'auth.json'
    auth.touch(mode=0o600)
    auth.write_text(json.dumps({'openai-codex': {
        'type': 'oauth', 'access': 'dummy-access', 'refresh': 'dummy-refresh',
        'expires': 4102444800000, 'accountId': 'dummy-account',
    }}))
    warning = 'This may use account quota and incur charges.'
    prompt = '/allow or /deny followed by '
    with fixture.serve():
        with fixture.client() as first:
            session = header(first, 'controller')
            with fixture.client(session) as second:
                header(second, 'observer', session)
                first.send('check approval\r')
                fixture.turns(b'turn 1\n')
                for tty, role in ((first, 'controller'), (second, 'observer')):
                    header(tty, role, session, 'waiting')
                    tty.chat_frame(warning, 'Upload prompt: "tree"', 'Save to: "out.png"', timeout=TIMEOUT)
                    assert 'dummy-' not in tty.screen.text
                old = first.screen.display[-2].removeprefix(prompt)
                assert old.count(':') == 2 and prompt not in second.screen.text
                first.send(b'\x04')
                first.chat_frame('Work or drafts remain.', timeout=TIMEOUT)
                leave(first, b'/detach\r')
                second.chat_frame('No controller', warning, timeout=TIMEOUT)
                fixture.loaded(f'{session} waiting 1')
                second.send('/control claim\r')
                header(second, 'controller', session, 'waiting')
                second.chat_frame(prompt, timeout=TIMEOUT)
                current = second.screen.display[-2].removeprefix(prompt)
                assert current != old and current.count(':') == 2
                second.send(f'/allow {old}\r')
                second.chat_frame('Request rejected:', warning, timeout=TIMEOUT)
                fixture.loaded(f'{session} waiting 1')
                second.send(b'\x15')
                second.send(f'/deny {current}\r')
                fixture.turns(b'turn 2\n')
                second.chat_frame('root | controller | idle', 'assistant: No upload.', timeout=TIMEOUT)
                leave(second, b'\x04')
        assert not (fixture.home / 'out.png').exists()
        journal = (fixture.root / 'sessions' / f'{session}.jsonl').read_text()
        assert 'dummy-' not in journal and journal.count('Image request cancelled') == 1


def fifo_read(fd):
    if not select.select([fd], [], [], TIMEOUT)[0]:
        raise TimeoutError('the managed Bash child did not respond')
    return os.read(fd, 128)


def managed_crash(fixture):
    for name in ('observed', 'control'):
        os.mkfifo(fixture.home / name, 0o600)
    read = os.open(fixture.home / 'observed', os.O_RDONLY | os.O_NONBLOCK)
    control = os.open(fixture.home / 'control', os.O_RDWR | os.O_NONBLOCK)
    try:
        with fixture.serve(crash=True):
            with fixture.client() as tty:
                session = header(tty, 'controller')
                tty.send('check process\r')
                fixture.turns(b'turn 1\n')
                assert fifo_read(read) == f'{fixture.server.pid}\n'.encode()
                leave(tty, b'/detach\r')
            fixture.loaded(f'{session} running 0')
            journal = fixture.root / 'sessions' / f'{session}.jsonl'
            before = journal.read_bytes()
            call = json.loads(before.splitlines()[-1])
            assert call['name'] == 'bash' and call['call_id'] == 'managed'
            guard, = list((fixture.root / 'recovery').glob('*.json'))
            assert session in json.loads(guard.read_text())['sessions']
            fixture.server.kill()
            fixture.server.wait(timeout=TIMEOUT)

        with fixture.serve():
            def recover(*args):
                fixture.check_alive()
                result = subprocess.run([BIN / 'bd', 'recover', guard.stem, *args], **fixture.options,
                                        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TIMEOUT)
                assert result.returncode == 0, result
                return result.stdout

            with fixture.client(session, binary=BIN / 'bd') as legacy:
                legacy.expect('cannot safely open daemon-managed data', raw=True, timeout=TIMEOUT)
                assert legacy.proc.wait(timeout=TIMEOUT) == 1
                assert termios.tcgetattr(legacy.slave) == legacy.before
            review = recover()
            assert '1 interrupted tool call' in review, review
            token = review.split('Review ID: ')[1].splitlines()[0]
            os.write(control, b'probe\n')
            assert fifo_read(read) == b'active\n'
            assert guard.exists() and before == journal.read_bytes()
            with fixture.client(session, prompt='no replay') as blocked:
                assert blocked.proc.wait(timeout=TIMEOUT) == 1
                assert termios.tcgetattr(blocked.slave) == blocked.before
            fixture.loaded()
            assert before == journal.read_bytes()
            os.write(control, b'done\n')
            assert fifo_read(read) == b''
            assert 'guard cleared' in recover('--confirm', token)
            assert not guard.exists() and before == journal.read_bytes()
            with fixture.client(session) as resumed:
                header(resumed, 'controller', session)
                resumed.chat_frame('bash: Interrupted', timeout=TIMEOUT)
                leave(resumed, b'\x04')
            assert before == journal.read_bytes()
    finally:
        os.write(control, b'done\n')
        os.close(control)
        os.close(read)


def resume(fixture, session):
    with fixture.client(session) as tty:
        header(tty, 'controller', session)
        tty.chat_frame('assistant: Updated.', timeout=TIMEOUT)
        leave(tty, b'\x04')
    fixture.loaded(f'{session} idle 0')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('bd terminal test requires Python assertions')
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-pty-') as tmp:
        check_ownership(Fixture(Path(tmp).resolve()))
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-pty-') as tmp:
        fixture = Fixture(Path(tmp).resolve())
        with fixture.serve():
            session, path, journal = detached_run(fixture)
            resume(fixture, session)
        assert path.read_bytes() == journal
        with fixture.serve():
            resume(fixture, session)
            fork_and_restore(fixture, session)
        assert path.read_bytes() == journal
        assert fixture.note.read_bytes() == b'new'
        with fixture.serve():
            busy_child(fixture)
        assert path.read_bytes() == journal and fixture.note.read_bytes() == b'new'
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-pty-') as tmp:
        managed_crash(Fixture(Path(tmp).resolve()))
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-pty-') as tmp:
        approval_handoff(Fixture(Path(tmp).resolve()))
    print('PASS: exclusive execution in both startup orders, approval handoff, managed child across SIGKILL, recovery, isolated PTYs, drafts, resize, detach, three offline turns, warm and cold resume, watch, fork, control, root routing, Esc, TTY and daemon cleanup')
