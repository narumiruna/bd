import concurrent.futures
import fcntl
import json
import os
import pathlib
import signal
import socket
import stat
import subprocess
import tempfile
import threading
import time


BD = pathlib.Path(__file__).resolve().parents[1] / 'bin' / 'bd'


def command(home, action, expected=0):
    result = subprocess.run(
        [BD, 'daemon', action], cwd=home, env={'HOME': str(home)}, stdin=subprocess.DEVNULL,
        capture_output=True, text=True, timeout=12,
    )
    assert result.returncode == expected, (action, result.returncode, result.stdout, result.stderr)
    return result.stdout + result.stderr


def connect(path):
    stream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    stream.settimeout(3)
    try:
        stream.connect(str(path))
    except BaseException:
        stream.close()
        raise
    return stream


def rpc(stream, reader, request_id, method, params=None):
    request = {'jsonrpc': '2.0', 'id': request_id, 'method': method}
    if params is not None:
        request['params'] = params
    stream.sendall(json.dumps(request).encode() + b'\n')
    response = json.loads(reader.readline())
    assert response['jsonrpc'] == '2.0' and response['id'] == request_id, response
    return response


def initialize(stream, reader, capabilities):
    hello = {'major': 1, 'minor': 0, 'capabilities': capabilities}
    reply = rpc(stream, reader, 1, 'initialize', hello)['result']
    assert sorted(reply['capabilities']) == sorted(capabilities), reply
    return reply['instance_id']


def check_loaded(path, expected):
    with connect(path) as stream, stream.makefile('rb') as reader:
        instance = initialize(stream, reader, ['history', 'run'])
        deadline = time.monotonic() + 5
        request_id = 2
        while True:
            sessions = rpc(stream, reader, request_id, 'session/loaded/list')['result']['sessions']
            counts = {s['session_id']: s['subscribers'] for s in sessions}
            if counts == expected and len(sessions) == len(expected):
                return instance
            if time.monotonic() >= deadline:
                raise AssertionError(f'expected subscribers {expected}, got {sessions}')
            time.sleep(0.02)
            request_id += 1


def check_status(path):
    with connect(path) as stream, stream.makefile('rb') as reader:
        reply = rpc(stream, reader, 1, 'initialize', {'major': 99, 'minor': 0, 'capabilities': []})
        assert reply['error']['data'] == 'incompatible_version', reply
        reply = rpc(stream, reader, 2, 'session/list')
        assert reply['error']['data'] == 'incompatible_version', reply
        info = rpc(stream, reader, 3, 'daemon/status')['result']
        assert not info['closing'] and info['blockers'] == [] and info['loaded'] == 0, info
        return info['instance_id']


def unlocked(lock):
    with lock.open('rb') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


def lifecycle(home):
    root = home / '.bd'
    path = root / 'daemon.sock'
    lock = root / 'daemon.lock'
    assert 'not running' in command(home, 'status', 1)
    assert 'not running' in command(home, 'stop')
    assert not root.exists()
    barrier = threading.Barrier(10, timeout=10)

    def start(_):
        barrier.wait()
        return command(home, 'start')

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            replies = list(pool.map(start, range(10)))
        first = check_status(path)
        assert all(first in reply for reply in replies), replies
        assert first in command(home, 'status')
        assert stat.S_IMODE(root.stat().st_mode) == 0o700
        assert stat.S_ISSOCK(path.lstat().st_mode) and stat.S_IMODE(path.lstat().st_mode) == 0o600
        assert path.lstat().st_uid == os.geteuid()
        for lease in (lock, root / 'execution.lock'):
            with lease.open('rb') as handle:
                try:
                    fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass
                else:
                    raise AssertionError(f'daemon does not hold an exclusive lock on {lease}')
        with connect(path) as incomplete:
            incomplete.sendall(b'{"jsonrpc":')
            assert first in command(home, 'status')
        second = command(home, 'restart')
        new = check_status(path)
        assert first != new and new in second, second
    finally:
        command(home, 'stop')
    assert not path.exists()
    unlocked(lock)
    unlocked(root / 'execution.lock')
    command(home, 'status', 1)
    assert not path.exists()


def history(home):
    root = home / '.bd'
    sessions = root / 'sessions'
    sessions.mkdir(mode=0o700)
    session_id = '017f22e2-79b0-7cc3-98c4-dc0c0c07398f'
    path = sessions / (session_id + '.jsonl')
    entries = [
        {'type': 'message', 'role': 'developer', 'content': 'private instructions', 'images': [], 'cwd': str(home)},
        {'type': 'message', 'role': 'user', 'content': 'what changed?', 'images': []},
        {'type': 'message', 'role': 'assistant', 'content': 'updated note.txt', 'images': []},
    ]
    before = ''.join(json.dumps(entry) + '\n' for entry in entries)
    path.write_text(before)
    path.chmod(0o600)
    (root / 'mcp.json').write_text('invalid config: do not load')
    try:
        for args in (['ls'], ['watch', session_id]):
            output = subprocess.run(
                [BD, *args], env={'HOME': str(home)}, cwd=home, stdin=subprocess.DEVNULL,
                capture_output=True, text=True, timeout=12, check=True,
            ).stdout
            if args == ['ls']:
                assert session_id in output and str(home) in output, output
            else:
                assert 'user: what changed?' in output and 'assistant: updated note.txt' in output, output
            assert 'private instructions' not in output
        assert path.read_text() == before
        assert not (root / 'agents').exists()
        assert 'loaded 0' in command(home, 'status')
        for capabilities, error in ((['history', 'run'], 'invalid_params'), (['history'], 'capability_required')):
            with connect(root / 'daemon.sock') as stream, stream.makefile('rb') as reader:
                initialize(stream, reader, capabilities)
                reply = rpc(stream, reader, 2, 'run/start', {})
                assert reply['error']['data'] == error, reply
        assert path.read_text() == before and not (root / 'agents').exists()
    finally:
        command(home, 'stop')


def recovery(home, survivor):
    root = home / '.bd'
    agent = '017f22e2-79b0-7cc3-98c4-dc0c0c073990'
    session = '017f22e2-79b0-7cc3-98c4-dc0c0c07398f'
    history_file = root / 'sessions' / (session + '.jsonl')
    call = dict(type='call', call_id='unknown', name='bash', arguments='{}')
    with history_file.open('a') as journal:
        journal.write(json.dumps(call) + '\n')
    before = history_file.read_bytes()
    (root / 'agents').mkdir(mode=0o700)
    guard = root / 'recovery' / (agent + '.json')
    tree = root / 'agents' / (agent + '.json')
    identity = home.stat()
    owner = dict(agent_id=agent, parent_agent_id=None, handle=1, name='root', writer=False,
                 by_tool=False, closed=False, paused=False, current_session_id=session)
    binding = dict(session_id=session, agent_id=agent, forked_from_session_id=None, legacy=True, has_history=True)
    process = foreground(home)
    try:
        instance = check_status(root / 'daemon.sock')
        marker = dict(version=1, root_agent_id=agent, instance_id=instance, dev=identity.st_dev,
                      inode=identity.st_ino, agents=[agent], sessions=[session])
        metadata = dict(version=1, root_agent_id=agent, agents=[owner], sessions=[binding])
        for path, data in [(tree, metadata), (guard, marker)]:
            path.write_text(json.dumps(data, separators=(',', ':')))
            path.chmod(0o600)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)
    assert process.returncode == -signal.SIGKILL
    assert (root / 'daemon.sock').is_socket()
    unlocked(root / 'daemon.lock')
    unlocked(root / 'execution.lock')

    def review(*options, expected=0):
        result = subprocess.run(
            [BD, 'recover', agent, *options], cwd=home, env={'HOME': str(home)}, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=12,
        )
        assert result.returncode == expected, (result.stdout, result.stderr)
        return result.stdout + result.stderr

    try:
        output = review()
        assert 'private instructions' not in output and 'what changed?' not in output
        assert '1 interrupted tool call' in output and 'external effects' in output, output
        assert survivor.poll() is None and guard.exists()
        assert check_status(root / 'daemon.sock') != instance
        log = subprocess.run(
            [BD, 'watch', session], env={'HOME': str(home)}, cwd=home, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=12, check=True,
        ).stdout
        assert 'bash: Interrupted' in log and 'Side effects' in log, log
        assert survivor.communicate(b'still running', timeout=3)[0] == b'still running'
        assert survivor.returncode == 0
        token = output.split('Review ID: ')[1].splitlines()[0]
        assert guard.exists() and len(token) == 64 and history_file.read_bytes() == before
        assert 'stale review' in review('--confirm', '0' * 64, expected=1)
        assert guard.exists()
        assert 'guard cleared' in review('--confirm', token)
        assert not guard.exists() and history_file.read_bytes() == before
        assert 'no recovery guard' in review(expected=1)
    finally:
        command(home, 'stop')


def foreground(home):
    path = home / '.bd' / 'daemon.sock'
    process = subprocess.Popen([BD, '--daemon-serve'], cwd=home, env={'HOME': str(home)}, stdin=subprocess.DEVNULL)
    try:
        until = time.monotonic() + 5
        while True:
            assert process.poll() is None
            try:
                check_status(path)
                break
            except (FileNotFoundError, ConnectionRefusedError):
                if time.monotonic() >= until:
                    raise TimeoutError('server did not become ready')
                threading.Event().wait(0.01)
        return process
    except BaseException:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)
        raise


def termination(home):
    path = home / '.bd' / 'daemon.sock'
    process = foreground(home)
    try:
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=5) == 0
        assert not path.exists()
        unlocked(home / '.bd' / 'daemon.lock')
        unlocked(home / '.bd' / 'execution.lock')
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('bd daemon test requires Python assertions')
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-daemon-') as tmp:
        home = pathlib.Path(tmp).resolve()
        lifecycle(home)
        history(home)
        with subprocess.Popen(['/bin/cat'], env={}, cwd=home, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as survivor:
            recovery(home, survivor)
        termination(home)
    print('PASS: ten concurrent starts, one execution daemon, run capability negotiation, read-only history, SIGKILL, guarded recovery, restart, stop, SIGTERM and cleanup')
