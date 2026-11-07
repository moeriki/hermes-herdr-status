import importlib.util
import pathlib
import sys
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('herdr_plugin', ROOT / '__init__.py', submodule_search_locations=[str(ROOT)])
plugin = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = plugin
spec.loader.exec_module(plugin)


class Context:
    def __init__(self):
        self.hooks = {}
    def register_hook(self, name, callback):
        self.hooks[name] = callback


class StatusTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.target = ('t7', '')
        self.ctx = Context()
        self.reporter = plugin.register_hooks(self.ctx, lambda: self.target,
            lambda target, state, kind='': self.events.append((target, state, kind)))

    def fire(self, event, **kw):
        self.ctx.hooks[event](session_id='session-a', **kw)

    def start(self):
        self.fire('pre_llm_call', turn_id='turn-a')

    def states(self):
        return [event[1] for event in self.events]

    def test_gateway_turn_goes_to_its_own_terminal(self):
        events = []
        ctx = Context()
        plugin.register_hooks(ctx, lambda: ('t7', ''), lambda target, state, kind='': events.append((target, state, kind)))
        ctx.hooks['pre_llm_call'](session_id='session-a', turn_id='turn-a')
        ctx.hooks['on_session_end'](session_id='session-a', turn_id='turn-a', completed=True)
        self.assertEqual(events, [(('t7', ''), 'working', ''), (('t7', ''), 'done', '')])

    def test_no_route_never_uses_gateway_terminal(self):
        self.target = None
        self.start()
        self.fire('on_session_end', completed=True)
        self.assertEqual(self.events, [])

    def test_concurrent_sessions_do_not_cross_report(self):
        self.start()
        self.target = ('t9', 'other-core')
        self.ctx.hooks['pre_llm_call'](session_id='session-b', turn_id='b')
        self.target = None
        self.fire('on_session_end', turn_id='turn-a', completed=True)
        self.ctx.hooks['on_session_end'](session_id='session-b', turn_id='b', failed=True)
        self.assertEqual(self.events[-2:], [(('t7', ''), 'done', ''), (('t9', 'other-core'), 'error', '')])

    def test_nested_questions_stay_blocked_until_all_resolved(self):
        self.start()
        self.fire('on_human_input_request', request_id='a', kind='clarify')
        self.fire('on_human_input_request', request_id='b', kind='sudo')
        self.fire('on_human_input_resolved', request_id='a', outcome='answered')
        self.assertEqual(self.events[-1][1:], ('blocked', 'auth'))
        self.fire('on_human_input_resolved', request_id='b', outcome='timeout')
        self.assertEqual(self.events[-1][1:], ('working', ''))

    def test_approval_and_human_wait_overlap(self):
        self.start()
        self.fire('pre_approval_request', command='test-command', tool_call_id='tool')
        self.fire('on_human_input_request', request_id='a', kind='approval')
        self.fire('post_approval_response', command='test-command', tool_call_id='tool', choice='deny')
        self.assertEqual(self.states(), ['working', 'blocked', 'blocked', 'blocked'])
        self.fire('on_human_input_resolved', request_id='a', outcome='denied')
        self.assertEqual(self.states(), ['working', 'blocked', 'blocked', 'blocked', 'working'])

    def test_duplicate_request_and_response_are_idempotent(self):
        self.start()
        for _ in range(2):
            self.fire('on_human_input_request', request_id='a', kind='clarify')
        for _ in range(2):
            self.fire('on_human_input_resolved', request_id='a')
        self.assertEqual(self.states(), ['working', 'blocked', 'working'])

    def test_failed_turn(self):
        self.start()
        self.fire('on_session_end', failed=True, completed=True)
        self.assertEqual(self.states(), ['working', 'error'])

    def test_approval_request_identity_survives_display_redaction(self):
        self.start()
        self.fire('pre_approval_request', request_id='r', command='before', pattern_key='a')
        self.fire('post_approval_response', request_id='r', command='redacted', pattern_key='b')
        self.assertEqual(self.states(), ['working', 'blocked', 'working'])

    def test_tool_identity_survives_display_redaction(self):
        self.start()
        self.fire('pre_approval_request', tool_call_id='tool', command='before')
        self.fire('post_approval_response', tool_call_id='tool', command='redacted')
        self.assertEqual(self.states(), ['working', 'blocked', 'working'])

    def test_smart_escalation_is_not_a_human_wait(self):
        self.start()
        self.fire('pre_approval_request', surface='smart', command='redacted')
        self.fire('pre_approval_request', surface='cli', command='original')
        self.fire('post_approval_response', surface='cli', command='original')
        self.assertEqual(self.states(), ['working', 'blocked', 'working'])

    def test_distinct_request_ids_remain_independent(self):
        self.start()
        self.fire('pre_approval_request', request_id='a', command='same')
        self.fire('pre_approval_request', request_id='b', command='same')
        self.fire('post_approval_response', request_id='a', command='same')
        self.assertEqual(self.events[-1][1], 'blocked')
        self.fire('post_approval_response', request_id='b', command='same')
        self.assertEqual(self.events[-1][1], 'working')

    def test_cancelled_turn_is_idle_not_success(self):
        self.start()
        self.fire('on_session_end', interrupted=True, completed=True)
        self.assertEqual(self.states(), ['working', 'idle'])

    def test_empty_or_policy_blocked_turn_is_not_done(self):
        self.start()
        self.fire('on_session_end', completed=False)
        self.assertEqual(self.states(), ['working', 'idle'])

    def test_reset_ignores_late_completion_and_human_response(self):
        self.start()
        self.fire('on_human_input_request', request_id='a')
        self.fire('on_session_reset')
        self.fire('on_session_end', turn_id='turn-a', completed=True)
        self.fire('on_human_input_resolved', request_id='a')
        self.assertEqual(self.states(), ['working', 'blocked', 'idle'])

    def test_late_completion_cannot_finish_a_newer_turn(self):
        self.start()
        self.fire('pre_llm_call', turn_id='new')
        self.fire('on_session_end', turn_id='turn-a', completed=True)
        self.assertEqual(self.states(), ['working', 'working'])
        self.fire('on_session_end', turn_id='new', completed=True)
        self.assertEqual(self.states(), ['working', 'working', 'done'])

    def test_finalize_uses_remembered_route_outside_turn_context(self):
        self.start()
        self.target = None
        self.fire('on_session_finalize')
        self.fire('on_human_input_resolved', request_id='a')
        self.assertEqual(self.states(), ['working', 'clear'])

    def test_subagent_does_not_own_parent_terminal(self):
        self.fire('pre_llm_call', parent_session_id='parent')
        self.assertEqual(self.events, [])

    def test_transport_failure_is_fail_open(self):
        def broken(*args):
            raise OSError('unavailable')
        plugin.register_hooks(self.ctx, lambda: self.target, broken)
        self.start()
        self.assertEqual(self.events, [])

    def test_idle_session_registration_does_not_interrupt_working(self):
        self.fire('on_session_start')
        self.start()
        self.fire('on_session_start')
        self.assertEqual(self.states(), ['idle', 'working'])

    def test_remote_client_and_ambient_gateway_env_are_ignored(self):
        from agent.session_client_env import client_env_scope
        from herdr_plugin.transport import session_target
        with patch.dict('os.environ', {'HC_TERMINAL_ID': 't99'}):
            self.assertIsNone(session_target())
            with client_env_scope({'HC_TERMINAL_ID': 't7'}, local=False):
                self.assertIsNone(session_target())
            with client_env_scope({'HC_TERMINAL_ID': 't7', 'HC_SESSION': 'test'}, local=True):
                self.assertEqual(session_target(), ('t7', 'test'))

    def test_route_validation_rejects_remote_and_injected_addresses(self):
        from agent.session_client_env import client_env_scope
        from herdr_plugin.transport import session_target
        for address in ('machine/t7', '../t7', 't7\x1b', ''):
            with client_env_scope({'HC_TERMINAL_ID': address}, local=True):
                self.assertIsNone(session_target())


if __name__ == '__main__':
    unittest.main()
