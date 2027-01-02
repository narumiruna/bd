import json
import os
import runpy
import select
import signal
import socket
import subprocess
import tempfile
import termios
import time
from contextlib import contextmanager
from http.server import HTTPServer
from pathlib import Path
from uuid import UUID


BIN = Path(__file__).resolve().parents[1] / 'bin'
BD = BIN / 'bd'
FIXTURE = BIN / 'bd-daemon-fixture'
smoke = runpy.run_path(str(Path(__file__).with_name('bd-smoke.py')))
Terminal = smoke['Terminal']
daemon = runpy.run_path(str(Path(__file__).with_name('test-bd-daemon.py')))
TIMEOUT = 12


def options(home):
    return dict(cwd=home, env={'HOME': str(home), 'TERM': 'xterm-256color'})


def configure_model(root):
    root.mkdir(mode=0o700)
    settings = root / 'settings.json'
    settings.touch(mode=0o600)
    settings.write_text('{"provider":"openai","model":"gpt-5.4-mini"}')


@contextmanager
def terminal(home, *args, binary=BD):
    tty = Terminal(home)
    try:
        tty.proc = subprocess.Popen([binary, *args], **options(home), stdin=tty.slave, stdout=tty.slave,
                                    stderr=tty.slave, start_new_session=True)
        yield tty
    finally:
        tty.cleanup()


class Fixture:
    def __init__(self, home):
        self.home = home
        self.options = options(home)
        self.root = home / '.bd'
        self.socket = self.root / 'daemon.sock'
        self.note = home / 'note'
        self.note.write_bytes(b'old')
        (home / 'fixture').write_bytes(b'offline')
        configure_model(self.root)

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
                result = subprocess.run([BD, 'daemon', 'stop'], **self.options,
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

    def client(self, session=None, prompt=None, binary=FIXTURE):
        self.check_alive()
        assert self.socket.is_socket()
        args = ['--no-mcp', '-na']
        if session:
            args.extend(['-r', session])
        if prompt:
            args.extend(['-p', prompt])
        return terminal(self.home, *args, binary=binary)


def header(tty, role, session=None, activity='idle', size='110x24', name='root', details=()):
    status = f'{name} · {role} · {activity}'
    if activity == 'waiting':
        tty.chat_frame('Review request', status, timeout=TIMEOUT)
        return session
    prompt = 'Ask bd to work' if activity == 'idle' else 'Steer the current task'
    frame = tty.chat_frame('◆ bd', prompt, '╭─', '╰─', timeout=TIMEOUT)
    assert 'Session: ' not in frame and 'Size: ' not in frame, frame
    rows, cols = tty.screen.size
    assert f'{cols}x{rows}' == size
    tty.send('/session\r')
    tty.chat_frame('bd session', 'Session: ', status, *details, timeout=TIMEOUT)
    rows = tty.screen.display
    if session is None:
        session = rows[1].removeprefix('Session: ')
        parsed = UUID(session)
        assert str(parsed) == session and parsed.version == 7, rows
    assert rows[1:3] == [f'Session: {session}', status], rows
    assert not termios.tcgetattr(tty.slave)[3] & termios.ICANON
    tty.send(b'\x1b')
    tty.chat_frame('◆ bd', prompt, timeout=TIMEOUT)
    return session


def leave(tty, keys):
    assert tty.proc.poll() is None
    tty.send(keys)
    tty.expect('\x1b[?1049l', raw=True, timeout=TIMEOUT)
    code = tty.proc.wait(timeout=TIMEOUT)
    assert code == 0, (code, tty.transcript[-1000:])
    assert termios.tcgetattr(tty.slave) == tty.before


def embedded(tty):
    frame = tty.chat_frame('What should we work on?', '/login to sign in', timeout=TIMEOUT)
    assert 'Session: ' not in frame and 'Shared daemon' not in frame, frame
    assert not termios.tcgetattr(tty.slave)[3] & termios.ICANON


def check_no_daemon(home):
    root = home / '.bd'
    path = root / 'daemon.sock'
    assert not root.exists()
    for args, status in ((['--help'], 0), (['--version'], 0), (['--no-daemon', '--no-daemon'], 2), ([], 1)):
        cmd = subprocess.run([BD, *args], **options(home), stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT)
        assert cmd.returncode == status and not root.exists(), cmd
        if args == ['--help']:
            assert b'--no-daemon' in cmd.stdout
    try:
        with terminal(home, '--no-daemon') as tty:
            embedded(tty)
            assert not os.path.lexists(path) and not (root / 'daemon.lock').exists()
            leave(tty, b'\x04')
        assert not os.path.lexists(path) and not (root / 'daemon.lock').exists()
    finally:
        if path.is_socket():
            daemon['command'](home, 'stop')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(path))
        path.chmod(0o600)
        listener.listen()
        with terminal(home, '--no-daemon') as tty:
            embedded(tty)
            leave(tty, b'\x04')
        assert not select.select([listener], [], [], 0)[0], 'standalone terminal contacted the daemon socket'
        assert not (root / 'daemon.lock').exists()


def automatic_start(home):
    root = home / '.bd'
    path = root / 'daemon.sock'
    configure_model(root)
    loaded = daemon['check_loaded']
    try:
        with terminal(home, '--no-daemon') as independent:
            embedded(independent)
            assert not path.exists()
            with terminal(home) as first, terminal(home) as second:
                session = header(first, 'controller')
                other = header(second, 'controller')
                assert session != other
                instance = loaded(path, {session: 1, other: 1})
                assert instance in daemon['command'](home, 'status')
                leave(independent, b'\x04')
                with terminal(home, '--no-daemon') as standalone:
                    embedded(standalone)
                    assert loaded(path, {session: 1, other: 1}) == instance
                    leave(standalone, b'\x04')
                assert not list((root / 'sessions').glob('*.jsonl'))
                leave(second, b'\x04')
                with terminal(home, '-r', session) as observer:
                    header(observer, 'observer', session)
                    assert loaded(path, {session: 2, other: 0}) == instance
                    leave(first, b'/detach\r')
                    observer.chat_frame('No controller', timeout=TIMEOUT)
                    observer.send('/control claim\r')
                    header(observer, 'controller', session)
                    leave(observer, b'/detach\r')
        assert loaded(path, {session: 0, other: 0}) == instance
        with terminal(home, '-r', session) as resumed:
            header(resumed, 'controller', session)
            assert loaded(path, {session: 1, other: 0}) == instance
            leave(resumed, b'\x04')
        assert loaded(path, {session: 0, other: 0}) == instance
    finally:
        stopped = daemon['command'](home, 'stop')
    assert 'daemon stopped' in stopped and not os.path.lexists(path), stopped
    assert not list((root / 'recovery').glob('*.json'))
    daemon['unlocked'](root / 'daemon.lock')
    daemon['unlocked'](root / 'execution.lock')
    assert 'not running' in daemon['command'](home, 'status', 1)


def shared_ui(home):
    root = home / '.bd'
    configure_model(root)
    auth = root / 'auth.json'
    auth.touch(mode=0o600)
    auth.write_text('{"openai":{"type":"api_key","key":"sk-FAKE"}}')
    bindings = root / 'keybindings.json'
    bindings.touch(mode=0o600)
    bindings.write_text('{"select_model":"Ctrl+R"}')
    try:
        with terminal(home) as tty:
            termios.tcsetwinsize(tty.slave, (48, 91))
            frame = tty.chat_frame('◆ bd', 'What should we work on?', 'Bash (YOLO)', '╭─', '╰─',
                                   'openai · gpt-5.4-mini', 'Ctrl+D exit', cursor=(5, 46), timeout=TIMEOUT)
            assert 'controller' not in frame and 'Session: ' not in frame and 'Size: ' not in frame
            assert tty.screen.styled('◆ bd', '38;2;255;66;88')
            tty.send('/')
            tty.chat_frame('→ /model', '/settings', '/thinking', 'Tab complete')
            tty.send(b'\x03')
            tty.chat_frame('Ask bd to work')
            tty.send(b'\x12')
            tty.chat_frame('Type to filter', 'gpt-5.4-mini', 'Esc')
            tty.send('gpt-5.4-nano\r')
            tty.chat_frame('openai · gpt-5.4-nano', 'Ask bd to work')
            tty.send('/thinking\r')
            tty.chat_frame('Thinking level', 'Type to filter')
            tty.send('high\r')
            tty.chat_frame('Thinking: high', 'Ask bd to work')
            tty.send(b'\x1b[Znext draft')
            frame = tty.chat_frame('next draft', 'Thinking:')
            assert 'Thinking: high' not in frame
            tty.send(b'\x03/settings\r')
            tty.chat_frame('Auto compact', '60%', 'Approval')
            tty.send('compact\r')
            tty.chat_frame('Auto compact', '→ 60%')
            tty.send(b'\x1b[B\r')
            header(tty, 'controller', size='91x48', details=('threshold 61%',))
            tty.send('/agent new Bob\r')
            tty.chat_frame('○ root  ○ Bob', 'Ask bd to work')
            tty.send(b'Bob draft\x1b1')
            tty.chat_frame('Review drafts in Bob', 'Ask bd to work')
            tty.send(b'\x1b2')
            tty.chat_frame('Bob draft', cursor=(14, 46))
            tty.send(b'\x1b1root draft')
            tty.chat_frame('root draft', cursor=(15, 46))
            tty.send(b'\x1b[<0;13;2M')
            tty.chat_frame('Bob draft', cursor=(14, 46))
            tty.send(b'\x15/agent close\r')
            tty.chat_frame('root draft', cursor=(15, 46))
            tty.send(b'\x15')
            tty.chat_frame('Ask bd to work')
            termios.tcsetwinsize(tty.slave, (12, 42))
            tty.send('/help\r')
            tty.chat_frame('bd help', '↑↓ scroll', 'Esc back', cursor=None)
            tty.send(b'\x1b')
            tty.chat_frame('Ask bd to work', cursor=(3, 11))
            leave(tty, b'\x04')
        bindings.write_text('{"unknown":"Ctrl+R"}')
        with terminal(home) as tty:
            tty.expect('Invalid ~/.bd/keybindings.json', raw=True, timeout=TIMEOUT)
            assert tty.proc.wait(timeout=TIMEOUT) == 1
    finally:
        daemon['command'](home, 'stop')


def upgrade_sessions(home):
    root = home / '.bd'
    configure_model(root)
    (root / 'settings.json').write_text('{"provider":"openai","model":"retired-model"}')
    auth = root / 'auth.json'
    auth.touch(mode=0o600)
    auth.write_text('{"openai":{"type":"api_key","key":"sk-FAKE"}}')
    session = 'q3J9Xk_2mN8vL0aBcD-eFg'
    journal = root / 'sessions' / (session + '.jsonl')
    journal.parent.mkdir(mode=0o700)
    journal.touch(mode=0o600)
    original = b'{"type":"message","role":"developer","content":"old","images":[]}\n' \
        b'{"type":"message","role":"user","content":"legacy question","images":[]}\n'
    journal.write_bytes(original)
    try:
        with terminal(home, '-p', 'not sent') as rejected:
            rejected.expect('Not sent.', raw=True, timeout=TIMEOUT)
            assert rejected.proc.wait(timeout=TIMEOUT) == 1
        with terminal(home) as setup:
            setup.chat_frame('Startup model unavailable', timeout=TIMEOUT)
            setup.send('/model openai still-retired\r')
            setup.chat_frame('Model unavailable.', timeout=TIMEOUT)
            setup.send('/model openai gpt-5.4-mini\r')
            empty = header(setup, 'controller')
            leave(setup, b'\x04')
        daemon['command'](home, 'stop')
        with terminal(home, '-r', session, '-p', 'not sent') as rejected:
            rejected.expect('Resume without -p', raw=True, timeout=TIMEOUT)
            assert rejected.proc.wait(timeout=TIMEOUT) == 1
        with terminal(home, '-r', session) as cancelled:
            cancelled.chat_frame('No saved project.', str(home), timeout=TIMEOUT)
            cancelled.send(b'\x1b')
            assert cancelled.proc.wait(timeout=TIMEOUT) == 1
        for flag, target in (('-r', empty), ('--fork', session), ('-r', session)):
            with terminal(home, flag, target) as client:
                client.chat_frame('No saved project.', str(home), timeout=TIMEOUT)
                client.send('yes\r')
                opened = header(client, 'controller', target if flag == '-r' else None)
                assert (opened == target) == (flag == '-r')
                if target == session:
                    client.chat_frame('legacy question', timeout=TIMEOUT)
                leave(client, b'\x04')
        assert journal.read_bytes() == original
    finally:
        daemon['command'](home, 'stop')


def production_run(home, router):
    def respond(path, payload):
        router.mime = 'application/json' if isinstance(payload, dict) else 'text/event-stream'
        router.reply = (json.dumps(payload) if isinstance(payload, dict) else payload).encode()
        assert select.select([router], [], [], TIMEOUT)[0], path
        router.handle_request()
        url, headers, body = router.received
        assert url == path and 'Authorization' not in headers
        return body

    try:
        with terminal(home) as setup:
            setup.chat_frame('What should we work on?', '/login to sign in', timeout=TIMEOUT)
            setup.send('/login llama.cpp\r')
            setup.chat_frame(smoke['LOOPBACK_FIELD'], timeout=TIMEOUT)
            setup.send(f'http://127.0.0.1:{router.server_port}\r')
            setup.chat_frame(smoke['ROUTER_KEY_FIELD'], timeout=TIMEOUT)
            setup.send('\r')
            respond('/models', {'data': [{'id': 'smoke', 'status': {'value': 'loaded'}}]})
            respond('/props', {})
            setup.chat_frame('/model PROVIDER MODEL', timeout=TIMEOUT)
            setup.send('/model llama.cpp smoke high\r')
            setup.chat_frame('Use /thinking in chat to set effort.', timeout=TIMEOUT)
            setup.send(b'first draft\x1b[D\x0c')
            setup.chat_frame('Type to filter', 'smoke', timeout=TIMEOUT)
            setup.send('\r')
            setup.chat_frame('llama.cpp · smoke', 'first draft', timeout=TIMEOUT)
            setup.send(b'!\x05')
            setup.chat_frame('first draf!t', timeout=TIMEOUT)
            setup.send(b'\x03')
            header(setup, 'controller')
            setup.send('/model\r')
            setup.chat_frame('Type to filter', 'smoke', timeout=TIMEOUT)
            setup.send(b'\x1b')
            setup.chat_frame('Ask bd to work', timeout=TIMEOUT)
            setup.send('/help\r')
            setup.chat_frame('/control [claim|release]', 'Esc back', timeout=TIMEOUT)
            setup.send(b'\x1b')
            setup.chat_frame('llama.cpp · smoke', timeout=TIMEOUT)
            leave(setup, b'\x04')
        with terminal(home) as fresh:
            fresh.chat_frame('llama.cpp · smoke', 'Ask bd to work', timeout=TIMEOUT)
            assert not select.select([router], [], [], 0)[0]
            fresh.send('/model\r')
            respond('/models', {'data': [{'id': 'second', 'status': {'value': 'loaded'}}]})
            respond('/props', {})
            fresh.chat_frame('Type to filter', 'second', timeout=TIMEOUT)
            fresh.send(b'\x1b')
            fresh.chat_frame('Ask bd to work', timeout=TIMEOUT)
            fresh.send(b'draft\x0c')
            fresh.chat_frame('Type to filter', 'second', timeout=TIMEOUT)
            assert not select.select([router], [], [], 0)[0]
            fresh.send(b'\x1b')
            fresh.chat_frame('❯ draft', timeout=TIMEOUT)
            leave(fresh, b'\x03\x04')
        with terminal(home) as exact:
            exact.chat_frame('Ask bd to work', timeout=TIMEOUT)
            exact.send('/model llama.cpp/second\r')
            exact.chat_frame('Loading llama.cpp models', timeout=TIMEOUT)
            exact.send('next draft')
            respond('/models', {'data': [{'id': 'second', 'status': {'value': 'loaded'}}]})
            respond('/props', {})
            exact.chat_frame('llama.cpp · second', '❯ next draft', timeout=TIMEOUT)
            leave(exact, b'\x03\x04')
        with terminal(home) as cycling:
            cycling.chat_frame('Ask bd to work', timeout=TIMEOUT)
            cycling.send(b'first \x10middle ')
            cycling.chat_frame('Loading llama.cpp models', timeout=TIMEOUT)
            cycling.send('last')
            respond('/models', {'data': [{'id': 'smoke', 'status': {'value': 'loaded'}}]})
            respond('/props', {})
            cycling.chat_frame('❯ first middle last', timeout=TIMEOUT)
            leave(cycling, b'\x03\x04')
        with terminal(home) as cycling:
            cycling.chat_frame('Ask bd to work', timeout=TIMEOUT)
            cycling.send(b'\x10')
            cycling.chat_frame('Loading llama.cpp models', timeout=TIMEOUT)
            cycling.send('/control\r')
            cycling.read(0.1)
            cycling.send('next draft')
            respond('/models', {'data': [{'id': 'smoke', 'status': {'value': 'loaded'}}]})
            respond('/props', {})
            cycling.chat_frame('❯ next draft', timeout=TIMEOUT)
            leave(cycling, b'\x03\x04')
        with terminal(home, '-p', 'check background') as first:
            session = header(first, 'controller', activity='running')
            assert select.select([router], [], [], TIMEOUT)[0]
            leave(first, b'/detach\r')
        answer = 'first line\n' + ('0123456789' * 300) + '\nlast line'
        event = {'choices': [{'delta': {'content': answer}, 'finish_reason': 'stop'}]}
        body = respond('/v1/chat/completions', 'data: ' + json.dumps(event) + '\n\ndata: [DONE]\n\n')
        assert json.loads(body)['messages'][-1]['content'] == 'check background'
        with terminal(home, '-r', session) as resumed:
            resumed.chat_frame('last line', 'Ask bd to work', timeout=TIMEOUT)
            resumed.send(b'\x1b[5~')
            resumed.chat_frame('◆ Agent root', 'first line', timeout=TIMEOUT)
            resumed.send(b'\x0c')
            respond('/models', {'data': []})
            respond('/props', {})
            resumed.chat_frame('Check the router and retry /model.', timeout=TIMEOUT)
            resumed.send('/settings\r')
            resumed.chat_frame('Auto compact', 'Approval', timeout=TIMEOUT)
            resumed.send('\r')
            resumed.chat_frame('Loading llama.cpp models', 'Esc cancel', timeout=TIMEOUT)
            respond('/models', {'data': [{'id': 'third', 'status': {'value': 'loaded'}}]})
            respond('/props', {})
            resumed.chat_frame('Type to filter', 'third', timeout=TIMEOUT)
            resumed.send(b'\x1b')
            resumed.chat_frame('Ask bd to work', timeout=TIMEOUT)
            leave(resumed, b'\x04')
        with terminal(home, '--fork', session) as forked:
            assert header(forked, 'controller') != session
            forked.chat_frame('last line', timeout=TIMEOUT)
            leave(forked, b'\x04')
        assert not select.select([router], [], [], 0)[0]
        with terminal(home, '--no-daemon', '-p', 'separate chat') as local:
            event = {'choices': [{'delta': {'content': 'standalone reply'}, 'finish_reason': 'stop'}]}
            body = respond('/v1/chat/completions', 'data: ' + json.dumps(event) + '\n\ndata: [DONE]\n\n')
            assert json.loads(body)['messages'][-1]['content'] == 'separate chat'
            local.chat_frame('standalone reply', 'Ask bd to work', timeout=TIMEOUT)
            leave(local, b'\x04')
        journal, = (home / '.bd/standalone/sessions').glob('*.jsonl')
        assert 'standalone reply' in journal.read_text()
        assert journal.stem not in subprocess.check_output([BD, 'ls'], **options(home), text=True, timeout=TIMEOUT)
        (home / '.bd/settings.json').unlink()
        with terminal(home) as setup:
            setup.chat_frame('What should we work on?', timeout=TIMEOUT)
            setup.send('/model\r')
            respond('/models', {'data': [{'id': 'previous', 'status': {'value': 'loaded'}}]})
            respond('/props', {})
            setup.chat_frame('Type to filter', 'previous', timeout=TIMEOUT)
            setup.send(b'\x1b')
            setup.chat_frame('Ask bd to work', timeout=TIMEOUT)
            setup.send('/model llama.cpp smoke\r')
            setup.chat_frame('llama.cpp · smoke', 'Ask bd to work', timeout=TIMEOUT)
            leave(setup, b'\x04')
        with terminal(home) as cancelled:
            cancelled.chat_frame('Ask bd to work', timeout=TIMEOUT)
            cancelled.send(b'/detach\x0c\r')
            cancelled.chat_frame('Loading llama.cpp models', timeout=TIMEOUT)
            assert select.select([router], [], [], TIMEOUT)[0]
            cancelled.send(b'\x1b')
            cancelled.chat_frame('❯ /detach', 'Enter runs', timeout=TIMEOUT)
            leave(cancelled, b'\x03\x04')
    finally:
        daemon['command'](home, 'stop')
    with terminal(home, '--no-daemon', '-r', journal.stem) as local:
        local.chat_frame('standalone reply', timeout=TIMEOUT)
        leave(local, b'\x04')
    assert not (home / '.bd/daemon.sock').exists()


def reject_legacy_resume(home, session):
    with terminal(home, '--no-daemon', '--no-mcp', '-na', '-r', session) as blocked:
        blocked.expect('cannot safely open daemon-managed data', raw=True, timeout=TIMEOUT)
        assert blocked.proc.wait(timeout=TIMEOUT) == 1
        assert termios.tcgetattr(blocked.slave) == blocked.before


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
    with terminal(fixture.home, '--no-daemon', '--no-mcp', '-na', '-r', session) as legacy:
        legacy.chat_frame('legacy answer', timeout=TIMEOUT)
        for args in ([FIXTURE, 'serve'], [BD, '--daemon-serve']):
            conflict = subprocess.run(args, **fixture.options, stdin=subprocess.DEVNULL,
                                      capture_output=True, timeout=TIMEOUT)
            assert conflict.returncode == 1 and not os.path.lexists(fixture.socket), conflict
            daemon['unlocked'](fixture.root / 'daemon.lock')
            assert not (fixture.root / 'agents').exists() and not (fixture.root / 'recovery').exists()
            assert journal.read_bytes() == before and legacy.proc.poll() is None
        leave(legacy, b'\x04')
    assert journal.read_bytes() == before
    with fixture.serve():
        reject_legacy_resume(fixture.home, session)
        read = subprocess.run([BD, 'watch', session], **fixture.options, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=TIMEOUT, check=True)
        assert b'assistant: legacy answer' in read.stdout
        with fixture.client(session) as owner:
            header(owner, 'controller', session)
            owner.chat_frame('◆ Agent root', 'legacy answer', timeout=TIMEOUT)
            with terminal(fixture.home, '--no-daemon') as standalone:
                embedded(standalone)
                standalone.send('/resume\r')
                frame = standalone.chat_frame('No previous conversations.', timeout=TIMEOUT)
                assert 'legacy answer' not in frame and 'question' not in frame, frame
                fixture.loaded(f'{session} idle 1')
                leave(standalone, b'\x04')
            assert list(sessions.glob('*.jsonl')) == [journal] and journal.read_bytes() == before
            fixture.loaded(f'{session} idle 1')
            leave(owner, b'\x04')
    reject_legacy_resume(fixture.home, session)
    assert journal.read_bytes() == before


def detached_run(fixture):
    with fixture.client() as first:
        session = header(first, 'controller')
        path = fixture.root / 'sessions' / f'{session}.jsonl'
        with fixture.client(session, binary=BD) as second:
            header(second, 'observer', session)
            header(first, 'controller', session, details=(f'Live: {fixture.home}', 'openai · gpt-5.4-mini',
                                                          f'Resume with bd --no-approve --no-mcp -r {session}'))
            first.send('/control release\r')
            header(first, 'observer', session)
            first.send('/control claim\r')
            header(first, 'controller', session)
            first.send('/settings threshold 43\r')
            for tty, role in ((first, 'controller'), (second, 'observer')):
                header(tty, role, session, details=('threshold 43%',))
            first.send('/reload\r')
            clients = [(first, 'controller', 'private-alpha'), (second, 'observer', 'private-beta')]
            for tty, role, draft in clients:
                termios.tcsetwinsize(tty.slave, (18, 90))
                header(tty, role, session, size='90x18')
                tty.send(draft)
            for tty, _, draft in clients:
                tty.chat_frame(draft, timeout=TIMEOUT)
                assert draft in tty.screen.display[-3]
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
    stop = subprocess.run([BD, 'daemon', 'stop'], **fixture.options,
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
                first.send(b'parked draft\x1b[A\x03/tree\r')
                first.chat_frame('Review the current draft first.', 'parked draft', timeout=TIMEOUT)
                first.send(b'\x03/tree\r')
                first.chat_frame('Session tree', '#1 user: update note', 'Updated.')
                first.send(b'\x1b')
                first.chat_frame('Ask bd to work')
                first.send('/fork\r')
                first.chat_frame('Fork session', '#1 user: update note')
                first.send(b'\r')
                first.chat_frame('❯ update note', '◆ bd', timeout=TIMEOUT)
                output, _ = watch.communicate(timeout=TIMEOUT)
                assert watch.returncode == 0 and output.count(b'assistant: Updated.') == 1, output
            finally:
                if watch.poll() is None:
                    watch.kill()
        assert 'update note' in first.screen.display[-3]
        first.send(b'\x15')
        new = header(first, 'controller')
        assert new != session
        assert not (fixture.root / 'sessions' / f'{new}.jsonl').exists()
        first.send('/resume\r')
        first.chat_frame('Type to filter', 'Current', session)
        first.send(f'{session}\r')
        first.chat_frame('◆ Agent root', 'Updated.', timeout=TIMEOUT)
        header(first, 'controller', session)
        leave(first, b'\x04')


def observer_input(fixture):
    auth = fixture.root / 'auth.json'
    auth.touch(mode=0o600)
    auth.write_text('{"openai":{"type":"api_key","key":"sk-FAKE"}}')
    with fixture.client() as owner:
        root = header(owner, 'controller')
        with fixture.client(root, binary=BD) as observer:
            header(observer, 'observer', root)
            observer.send(b'\x1b[Z')
            observer.chat_frame('not_controller', timeout=TIMEOUT)
            observer.send(b'\x1b[Zmore typing')
            observer.chat_frame('❯ more typing', timeout=TIMEOUT)
            observer.send(b'\x03')
            observer.chat_frame('Ask bd to work')
            owner.send('\\!literal\r')
            fixture.turns(b'turn 1\n')
            owner.chat_frame('Esc stop', timeout=TIMEOUT)
            frame = observer.chat_frame('Steer the current task', 'Read only', timeout=TIMEOUT)
            assert 'Esc stop' not in frame
            owner.send(b'\x0csteering draft')
            owner.chat_frame('❯ steering draft', timeout=TIMEOUT)
            owner.send(b'\x03')
            owner.chat_frame('Steer the current task', timeout=TIMEOUT)
            owner.send(b'\x1b')
            header(owner, 'controller', root)
            owner.send(b'\x1b[A')
            owner.chat_frame('❯ \\!literal', timeout=TIMEOUT)
            leave(owner, b'\x03\x04')
            leave(observer, b'\x04')


def agent_catalog_failure(fixture):
    with fixture.client() as owner:
        root = header(owner, 'controller')
        backup = fixture.root / 'agents' / 'backup.txt'
        backup.write_text('unrelated')
        try:
            with fixture.client(root, binary=BD) as observer:
                observer.chat_frame('Cannot load agent tabs', 'Ask bd to work', timeout=TIMEOUT)
                header(observer, 'observer', root)
                leave(observer, b'\x04')
        finally:
            backup.unlink()
        leave(owner, b'\x04')


def undo_literal_recall(fixture):
    with fixture.client(binary=BD) as tty:
        root = header(tty, 'controller')
        tty.send('/agent new Bob\r')
        child = header(tty, 'controller', name='Bob')
        tty.send(b'\x1b1')
        header(tty, 'controller', root)
        tty.send('@Bob /detach\r')
        fixture.turns(b'turn 1\n')
        tty.send(b'\x1b2')
        header(tty, 'controller', child, 'running', name='Bob')
        tty.send(b'\x1b')
        header(tty, 'controller', child, name='Bob')
        tty.send(b'\x1b[Ax')
        tty.chat_frame('/detachx')
        tty.send(b'\x1b1')
        header(tty, 'controller', root)
        tty.send('@Bob another task\r')
        fixture.turns(b'turn 1\n')
        tty.send(b'\x1b2')
        tty.chat_frame('/detachx', 'Text only')
        tty.send(b'\x1f')
        tty.chat_frame('❯ /detach', 'Text only', 'Run failed.', cursor=(12, 22), timeout=TIMEOUT)
        tty.send('\r')
        fixture.turns(b'turn 1\n')
        tty.chat_frame('Ask bd to work', timeout=TIMEOUT)
        leave(tty, b'/detach\r')


def edited_recall(fixture):
    with fixture.client(binary=BD) as tty:
        root = header(tty, 'controller')
        tty.send('/agent new Bob\r')
        child = header(tty, 'controller', name='Bob')
        tty.send('prior question\r')
        fixture.turns(b'turn 1\n')
        tty.send(b'\x1b')
        header(tty, 'controller', child, name='Bob')
        tty.send(b'original draft\x1b[A\x03edited recall')
        tty.chat_frame('edited recall')
        tty.send(b'\x1b1')
        header(tty, 'controller', root)
        tty.send('@Bob another task\r')
        fixture.turns(b'turn 1\n')
        tty.send(b'\x1b2')
        tty.chat_frame('edited recall', 'Earlier draft available', timeout=TIMEOUT)
        tty.send(b'\x03/draft\r')
        tty.chat_frame('original draft', 'Draft from Bob', timeout=TIMEOUT)
        tty.send(b'\x03')
        tty.chat_frame('Ask bd to work', timeout=TIMEOUT)
        leave(tty, b'\x04')


def closed_tab_draft(fixture):
    with fixture.client() as owner:
        root = header(owner, 'controller')
        owner.send('/agent new Bob\r')
        child = header(owner, 'controller', name='Bob')
        with fixture.client(child) as observer:
            header(observer, 'observer', child, name='Bob')
            observer.send(b'private draft\x1b1')
            header(observer, 'observer', root)
            owner.send('/agent close\r')
            header(owner, 'controller', root)
            assert 'private draft' not in owner.screen.text
            deadline = time.monotonic() + TIMEOUT
            while 'Bob' in observer.screen.display[1] and time.monotonic() < deadline:
                observer.read(0.05)
            assert 'Bob' not in observer.screen.display[1]
            observer.send(b'\x04')
            observer.chat_frame('Use /draft', timeout=TIMEOUT)
            observer.send('/draft\r')
            observer.chat_frame('private draft', 'Draft from Bob', timeout=TIMEOUT)
            assert 'private draft' in observer.screen.display[-3]
            observer.send(b'\x03')
            observer.chat_frame('Ask bd to work', timeout=TIMEOUT)
            leave(observer, b'\x04')
        leave(owner, b'\x04')


def closed_selected_tab(fixture):
    with fixture.client() as owner:
        root = header(owner, 'controller')
        owner.send('/agent new Bob\r')
        child = header(owner, 'controller', name='Bob')
        with fixture.client(root, binary=BD) as observer:
            header(observer, 'observer', root)
            observer.send(b'root draft\x1b2')
            header(observer, 'observer', child, name='Bob')
            owner.send('/agent close\r')
            header(owner, 'controller', root)
            observer.chat_frame('Session switched.', timeout=TIMEOUT)
            for command in ('/login', '/logout'):
                observer.send(command)
                observer.chat_frame('❯ ' + command, timeout=TIMEOUT)
                observer.send('\r')
                observer.chat_frame('Session unavailable.', 'Ask bd to work', timeout=TIMEOUT)
            observer.send(b'\x1b1')
            observer.chat_frame('root draft', 'Read only', timeout=TIMEOUT)
            assert 'root draft' in observer.screen.display[-3]
            observer.send(b'\x03')
            header(observer, 'observer', root)
            leave(observer, b'\x04')
        leave(owner, b'\x04')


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
            with fixture.client(root) as observer:
                observer.chat_frame('● Bob', 'Read only', timeout=TIMEOUT)
                observer.send(b'\x04')
                observer.chat_frame('Work or drafts remain', timeout=TIMEOUT)
                leave(observer, b'/detach\r')
            first.send('/new\r')
            first.chat_frame('What should we work on?', 'Ready', timeout=TIMEOUT)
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
                second.chat_frame('Ask bd to work', '◆ Agent root', 'No upload.', timeout=TIMEOUT)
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
                result = subprocess.run([BD, 'recover', guard.stem, *args], **fixture.options,
                                        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TIMEOUT)
                assert result.returncode == 0, result
                return result.stdout

            reject_legacy_resume(fixture.home, session)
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
                resumed.chat_frame('bash', 'Interrupted', timeout=TIMEOUT)
                leave(resumed, b'\x04')
            assert before == journal.read_bytes()
    finally:
        os.write(control, b'done\n')
        os.close(control)
        os.close(read)


def resume(fixture, session):
    with fixture.client(session, binary=BD) as tty:
        header(tty, 'controller', session)
        tty.chat_frame('◆ Agent root', 'Updated.', timeout=TIMEOUT)
        leave(tty, b'\x04')
    fixture.loaded(f'{session} idle 0')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('bd terminal test requires Python assertions')
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-standalone-') as tmp:
        check_no_daemon(Path(tmp).resolve())
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-auto-') as tmp:
        automatic_start(Path(tmp).resolve())
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-ui-') as tmp:
        shared_ui(Path(tmp).resolve())
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-upgrade-') as tmp:
        upgrade_sessions(Path(tmp).resolve())
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-local-') as tmp:
        with HTTPServer(('127.0.0.1', 0), smoke['LocalRouter']) as router:
            production_run(Path(tmp).resolve(), router)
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
            observer_input(fixture)
            agent_catalog_failure(fixture)
            edited_recall(fixture)
        with fixture.serve():
            undo_literal_recall(fixture)
        with fixture.serve():
            closed_tab_draft(fixture)
            closed_selected_tab(fixture)
        with fixture.serve():
            busy_child(fixture)
        assert path.read_bytes() == journal and fixture.note.read_bytes() == b'new'
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-pty-') as tmp:
        managed_crash(Fixture(Path(tmp).resolve()))
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-pty-') as tmp:
        approval_handoff(Fixture(Path(tmp).resolve()))
    print('PASS: original shared TUI, model, thinking, settings, history pickers, agent tabs, automatic shared daemon, loopback login and detached model response, independent standalone terminals, exclusive journal ownership, approval handoff, managed child across SIGKILL, recovery, isolated PTYs, drafts, resize, detach, three offline turns, warm and cold resume, watch, fork, control, root routing, Esc, TTY and daemon cleanup')
