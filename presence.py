"""Idle/exit discovery only. Turn states always come from gateway hooks."""
from __future__ import annotations

import json
import os
import threading

from .transport import ADDRESS, hc_env, is_hermes, run


def belongs_to_profile(terminal, profile):
    argv = terminal.get('argv') or []
    starts = [i for i, arg in enumerate(argv) if os.path.basename(arg) == 'hermes']
    if not starts:
        return False  # do not guess about shell strings, custom wrappers or embedded runtimes
    args = argv[starts[-1] + 1:]
    selected = 'default'
    for i, arg in enumerate(args):
        if arg in ('-p', '--profile') and i + 1 < len(args):
            selected = args[i + 1]
        elif arg.startswith('--profile='):
            selected = arg.partition('=')[2]
    return selected == profile


class Presence:
    def __init__(self, transport, reporter, profile='default', interval=2):
        self.transport = transport
        self.reporter = reporter
        self.profile = profile
        self.interval = interval
        self.stop = threading.Event()
        self.owned = set()
        self.thread = None

    def scan(self, terminals):
        live = {}
        for terminal in terminals:
            address = terminal.get('address', '')
            if not ADDRESS.fullmatch(address):
                continue
            # hc ls returns summaries (no argv/foreground and status is a string).
            # Fetch metadata, never terminal text, before recognizing a frontend.
            if terminal.get('state') == 'live' and 'argv' not in terminal:
                try:
                    terminal = self.transport.get((address, ''))
                except Exception:
                    continue
            live[address] = terminal
        with self.reporter.lock:
            known = {row['target']: row['pid'] for row in self.reporter.sessions.values()}
            for address, terminal in live.items():
                target = (address, '')
                if terminal.get('state') == 'live' and is_hermes(terminal) and belongs_to_profile(terminal, self.profile):
                    status = terminal.get('status') or {}
                    if target not in self.owned and target not in known and not status.get('state'):
                        if self.transport.emit(target, 'idle'):
                            self.owned.add(target)
            for target in self.owned | set(known):
                if target[1]:  # a non-default HC_SESSION is checked by exact route
                    try:
                        terminal = self.transport.get(target)
                    except Exception:
                        continue
                else:
                    terminal = live.get(target[0])
                alive = bool(terminal and terminal.get('state') == 'live')
                if alive and target in known:
                    try:
                        alive = self.transport.identity(target) == known[target]
                    except Exception:
                        continue
                elif alive:
                    alive = is_hermes(terminal)
                if not alive:
                    if terminal and terminal.get('state') == 'live':
                        if not self.transport.emit(target, 'clear'):
                            # Children/new owners can temporarily make clearing unsafe; retry later.
                            self.owned.add(target)
                            continue
                    self.owned.discard(target)
                    for sid in [sid for sid, row in self.reporter.sessions.items() if row['target'] == target]:
                        del self.reporter.sessions[sid]

    def loop(self):
        while not self.stop.is_set():
            try:
                self.scan(json.loads(run(['hc', 'ls', '--json'], hc_env(''))).get('terminals', []))
            except Exception:
                pass  # hc absent or unavailable must not disrupt the gateway
            self.stop.wait(self.interval)

    def start(self):
        self.thread = threading.Thread(target=self.loop, name='herdr-status-presence', daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=3)
