"""Gateway-owned Hermes status, routed to the local session's Herdr PTY."""
from __future__ import annotations

import hashlib
import logging
import threading

from .transport import Transport, session_target

log = logging.getLogger(__name__)
HOOKS = ('on_session_start', 'pre_llm_call', 'pre_approval_request',
         'post_approval_response', 'on_human_input_request', 'on_human_input_resolved',
         'on_session_end', 'on_session_reset', 'on_session_finalize', 'on_session_delete')


class Reporter:
    def __init__(self, resolve, emit):
        self.resolve = resolve
        self.emit = emit
        self.sessions = {}
        self.lock = threading.RLock()
        self.identify = lambda target: None

    def handle(self, event, **kw):
        # Never inspect prompts, messages, human answers or credentials.
        sid = kw.get('session_id')
        if not sid or kw.get('parent_session_id'):
            return
        with self.lock:
            row = self.sessions.get(sid)
            if event in ('on_session_start', 'pre_llm_call'):
                target = self.resolve()
                if not target:
                    return
                identity = self.identify(target)
                if row is None or row['target'] != target or row['pid'] != identity:
                    row = dict(target=target, turn='', active=False, waits={}, pid=identity)
                    self.sessions[sid] = row
            if row is None:
                return
            turn = kw.get('turn_id') or ''
            if turn and row['turn'] and turn != row['turn'] and event != 'pre_llm_call':
                return  # late callback from an older turn
            state, kind = None, ''
            if event == 'on_session_start':
                if not row['active']:
                    state = 'idle'
            elif event == 'pre_llm_call':
                if not row['active'] or (turn and turn != row['turn']):
                    row.update(turn=turn, active=True, waits={})
                state = 'blocked' if row['waits'] else 'working'
                kind = next(iter(row['waits'].values()), '')
            elif event in ('pre_approval_request', 'on_human_input_request',
                           'post_approval_response', 'on_human_input_resolved'):
                if not row['active']:
                    return
                human = event.startswith('on_human_input_')
                if human:
                    key = ('human', kw.get('request_id'))
                    if not key[1]:
                        return
                else:
                    # Smart-policy evaluation is not a human wait and escalation has no post hook.
                    if kw.get('surface') == 'smart':
                        return
                    # Prefer stable transport/tool identities over redacted display text.
                    identity = (('request', kw['request_id']) if kw.get('request_id') else
                                ('tool', kw['tool_call_id']) if kw.get('tool_call_id') else
                                ('legacy', kw.get('pattern_key', ''),
                                 hashlib.sha256(str(kw.get('command', '')).encode()).hexdigest()))
                    key = ('approval', kw.get('surface', ''), identity)
                opening = event in ('pre_approval_request', 'on_human_input_request')
                if opening:
                    if key in row['waits']:
                        return
                    raw = str(kw.get('kind', ''))
                    kind = ('auth' if any(s in raw for s in ('sudo', 'password', 'credential', 'auth'))
                            else 'question' if human and raw in ('clarify', 'question') else 'permission')
                    row['waits'][key] = kind
                else:
                    if key not in row['waits']:
                        return
                    del row['waits'][key]
                state = 'blocked' if row['waits'] else 'working'
                kind = next(iter(row['waits'].values()), '')
            elif event == 'on_session_end':
                if not row['active']:
                    return
                row.update(active=False, waits={})
                state = ('idle' if kw.get('interrupted') else 'error' if kw.get('failed')
                         else 'done' if kw.get('completed') else 'idle')
            elif event == 'on_session_reset':
                row.update(active=False, waits={}, turn='')
                state = 'idle'
            elif event in ('on_session_finalize', 'on_session_delete'):
                state = 'clear'
                del self.sessions[sid]
            # Herdr acknowledges replies with working; reassert any outstanding wait.
            if state is not None:
                self.emit(row['target'], state, kind)


def register_hooks(ctx, resolve=session_target, emit=None):
    reporter = Reporter(resolve, emit or Transport().emit)
    for name in HOOKS:
        def callback(_event=name, **kwargs):
            try:
                reporter.handle(_event, **kwargs)
            except Exception:
                # Status is fail-open. No payloads or exception messages (which can contain paths).
                log.debug('Herdr status observer unavailable')
        ctx.register_hook(name, callback)
    return reporter


def register(ctx):
    transport = Transport()
    reporter = register_hooks(ctx, emit=transport.emit)
    reporter.identify = transport.bind
    # Frontends no longer load plugins. Discover only Hermes program presence for idle/exit;
    # never infer working/blocked/done from screen text or process activity.
    from .presence import Presence
    presence = Presence(transport, reporter, profile=ctx.profile_name)
    presence.start()
    ctx.on_unload(presence.close)
