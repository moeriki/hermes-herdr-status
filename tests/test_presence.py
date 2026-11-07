import unittest
from types import SimpleNamespace
from test_status import plugin


class PresenceTests(unittest.TestCase):
    def test_hc_list_summary_is_resolved_before_discovery(self):
        self.transport.get = lambda target: self.terminal
        self.presence.scan([dict(address='t7', state='live', agent='hermes', status='idle')])
        self.assertIn((('t7', ''), 'idle'), self.sent)

    def setUp(self):
        self.ctx = SimpleNamespace(hooks={})
        self.ctx.register_hook = self.ctx.hooks.__setitem__
        self.sent = []
        self.identity = (10, 11, 12)
        self.transport = SimpleNamespace(
            emit=lambda *args: self.sent.append(args) or True,
            identity=lambda target: self.identity)
        self.reporter = plugin.register_hooks(self.ctx, lambda: ('t7', ''), self.transport.emit)
        self.reporter.identify = self.transport.identity
        from herdr_plugin.presence import Presence
        self.presence = Presence(self.transport, self.reporter)
        self.terminal = dict(address='t7', state='live', argv=['/bin/hermes'],
                             foreground=dict(argv=['/bin/hermes'], pid=11), status={})

    def test_startup_idle(self):
        self.presence.scan([self.terminal])
        self.presence.scan([self.terminal])
        self.assertEqual(self.sent, [(('t7', ''), 'idle')])

    def test_other_profile_is_not_adopted(self):
        self.terminal['argv'] += ['--profile', 'other']
        self.presence.scan([self.terminal])
        self.assertEqual(self.sent, [])

    def test_transient_tool_pid_does_not_clear_bound_session(self):
        self.ctx.hooks['pre_llm_call'](session_id='s', turn_id='a')
        self.terminal['foreground'] = dict(argv=['hc', 'get'], pid=999)
        self.presence.scan([self.terminal])
        self.assertEqual([row[1] for row in self.sent], ['working'])
        self.assertIn('s', self.reporter.sessions)

    def test_changed_foreground_job_clears_and_forgets(self):
        self.ctx.hooks['pre_llm_call'](session_id='s', turn_id='a')
        self.identity = (10, 10, 12)
        self.presence.scan([self.terminal])
        self.assertEqual(self.sent[-1], (('t7', ''), 'clear'))
        self.assertEqual(self.reporter.sessions, {})

    def test_unsafe_clear_is_retried_without_forgetting_owner(self):
        self.ctx.hooks['pre_llm_call'](session_id='s', turn_id='a')
        self.identity = (10, 10, 12)
        self.transport.emit = lambda *args: False
        self.presence.scan([self.terminal])
        self.assertIn('s', self.reporter.sessions)
        self.assertIn(('t7', ''), self.presence.owned)
        self.transport.emit = lambda *args: True
        self.presence.scan([self.terminal])
        self.assertNotIn('s', self.reporter.sessions)
        self.assertNotIn(('t7', ''), self.presence.owned)
