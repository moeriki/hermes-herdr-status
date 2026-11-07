"""Bound-session identity and same-host POSIX PTY transport; no gateway-TTY fallback."""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess

ADDRESS = re.compile(r't[0-9a-z]+\Z')
SESSION = re.compile(r'[A-Za-z0-9_-]{1,64}\Z')
TTY = re.compile(r'(?:ttys[0-9]+|pts/[0-9]+)\Z')


def session_target():
    # This accessor returns {} for unbound AND remote clients. Never read os.environ here.
    from agent.session_client_env import tool_env
    env = tool_env()
    address, session = env.get('HC_TERMINAL_ID', ''), env.get('HC_SESSION', '')
    if not ADDRESS.fullmatch(address) or (session and not SESSION.fullmatch(session)):
        return None
    return address, session


def hc_env(session):
    env = dict(os.environ)
    # A gateway may itself have been launched inside Herdr; do not inherit its route.
    env.pop('HC_TERMINAL_ID', None)
    env.pop('HC_SESSION', None)
    if session:
        env['HC_SESSION'] = session
    return env


def run(argv, env=None):
    return subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, timeout=2, check=True).stdout


def is_hermes(terminal):
    argv = (terminal.get('foreground') or {}).get('argv') or []
    # Match actual Hermes entrypoints, not names/titles, transcript text or mere root shell argv.
    return any('hermes_bootstrap' in arg and 'hermes_cli' in arg for arg in argv) or any(
        arg.endswith(('/bin/hermes', '/hermes_cli/main.py', '/hermes-agent/cli.py')) for arg in argv)


def foreground_group(pid):
    # macOS rejects tcgetpgrp on another session's controlling TTY (ENOTTY).
    # ps exposes that terminal's foreground job without acquiring the terminal.
    group = int(run(['ps', '-o', 'tpgid=', '-p', str(pid)]).strip())
    return group if group > 0 else None


class Transport:
    def __init__(self):
        self.identities = {}

    def bind(self, target):
        identity = self.identity(target)
        if identity is not None:
            self.identities[target] = identity
        return identity

    def identity(self, target):
        terminal = self.get(target)
        pid = terminal.get('pid')
        if not isinstance(pid, int) or pid <= 0 or terminal.get('state') != 'live':
            return None
        tty = run(['ps', '-o', 'tty=', '-p', str(pid)]).strip()
        if not TTY.fullmatch(tty):
            return None
        path = '/dev/' + tty
        device = os.stat(path)
        if not stat.S_ISCHR(device.st_mode) or device.st_uid != os.getuid():
            return None
        fd = os.open(path, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            # Foreground job identity is stable while its tools spawn/exit.
            group = foreground_group(pid)
            return (pid, group, device.st_rdev) if group is not None else None
        finally:
            os.close(fd)

    def get(self, target):
        address, session = target
        if not ADDRESS.fullmatch(address) or (session and not SESSION.fullmatch(session)):
            raise ValueError('Invalid local Herdr route')
        return json.loads(run(['hc', 'get', address, '--json'], hc_env(session)))

    def emit(self, target, state, kind=''):
        if state not in ('idle', 'working', 'blocked', 'done', 'error', 'clear'):
            return False
        if kind not in ('', 'permission', 'question', 'auth'):
            return False
        try:
            terminal = self.get(target)
            if terminal.get('state') != 'live':
                return False
            current = terminal.get('status') or {}
            # Do not overwrite another program or clear its child records.
            if current.get('app') not in (None, '', 'hermes'):
                return False
            if state == 'clear' and terminal.get('records'):
                return False
            pid = terminal.get('pid')
            if not isinstance(pid, int) or pid <= 0:
                return False
            expected = self.identities.get(target)
            if expected is None:
                if not is_hermes(terminal):
                    return False
                expected = self.bind(target)
            if expected is None or expected[0] != pid:
                return False
            tty = run(['ps', '-o', 'tty=', '-p', str(pid)]).strip()
            if not TTY.fullmatch(tty):
                return False
            path = '/dev/' + tty
            device = os.stat(path)
            if not stat.S_ISCHR(device.st_mode) or device.st_uid != os.getuid():
                return False
            fd = os.open(path, os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
            try:
                if not os.isatty(fd) or os.fstat(fd).st_rdev != device.st_rdev:
                    return False
                # The open descriptor pins this PTY; never reopen its path for the write.
                # Revalidate the core target, foreground job and ownership immediately before use.
                latest = self.get(target)
                if latest.get('pid') != pid or latest.get('state') != 'live':
                    return False
                if (latest.get('status') or {}).get('app') not in (None, '', 'hermes'):
                    return False
                if state == 'clear' and latest.get('records'):
                    return False
                if run(['ps', '-o', 'tty=', '-p', str(pid)]).strip() != tty:
                    return False
                if os.fstat(fd).st_uid != os.getuid() or device.st_rdev != expected[2]:
                    return False
                if state != 'clear' and foreground_group(pid) != expected[1]:
                    return False
                payload = f'\x1b]7501;state={state}:app=hermes'
                if state == 'blocked' and kind:
                    payload += ':kind=' + kind
                data = (payload + '\x1b\\').encode('ascii')
                success = os.write(fd, data) == len(data)
                if success and state == 'clear':
                    self.identities.pop(target, None)
                return success
            finally:
                os.close(fd)
        except (OSError, ValueError, subprocess.SubprocessError):
            return False
