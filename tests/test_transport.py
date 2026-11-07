import os
import stat
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch
from test_status import plugin
from herdr_plugin.transport import Transport


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.transport = Transport()
        self.target = ('t7', '')
        self.transport.identities[self.target] = (10, 11, 1)
        self.terminal = dict(pid=10, state='live', status=dict(app='hermes', state='working'))
        self.get = self.stack.enter_context(patch.object(self.transport, 'get', return_value=self.terminal))
        self.run = self.stack.enter_context(patch('herdr_plugin.transport.run', side_effect=lambda argv, *args: '11' if 'tpgid=' in argv else 'ttys123'))
        device = SimpleNamespace(st_mode=stat.S_IFCHR, st_uid=os.getuid(), st_rdev=1)
        for name, value in (('stat', device), ('fstat', device), ('open', 123),
                            ('isatty', True), ('tcgetpgrp', 11), ('close', None)):
            self.stack.enter_context(patch('herdr_plugin.transport.os.' + name, return_value=value))
        self.write = self.stack.enter_context(patch('herdr_plugin.transport.os.write', side_effect=lambda fd, data: len(data)))

    def test_valid_status_is_written_to_pinned_descriptor(self):
        self.assertTrue(self.transport.emit(self.target, 'working'))
        self.write.assert_called_once_with(123, b'\x1b]7501;state=working:app=hermes\x1b\\')

    def test_existing_children_prevent_clear(self):
        self.terminal['records'] = {'child': {'state': 'blocked'}}
        self.assertFalse(self.transport.emit(self.target, 'clear'))
        self.write.assert_not_called()

    def test_child_appearing_during_open_prevents_clear(self):
        self.get.side_effect = [self.terminal, dict(self.terminal, records={'child': {'state': 'working'}})]
        self.assertFalse(self.transport.emit(self.target, 'clear'))
        self.write.assert_not_called()

    def test_new_owner_during_open_prevents_write(self):
        self.get.side_effect = [self.terminal, dict(self.terminal, status=dict(app='other'))]
        self.assertFalse(self.transport.emit(self.target, 'working'))
        self.write.assert_not_called()

    def test_replaced_root_pid_prevents_write(self):
        self.get.side_effect = [self.terminal, dict(self.terminal, pid=999)]
        self.assertFalse(self.transport.emit(self.target, 'working'))
        self.write.assert_not_called()

    def test_foreground_job_changed_prevents_write(self):
        with patch('herdr_plugin.transport.foreground_group', return_value=999):
            self.assertFalse(self.transport.emit(self.target, 'working'))
        self.write.assert_not_called()

    def test_tty_mapping_changed_prevents_write(self):
        self.run.side_effect = ['ttys123', 'ttys456']
        self.assertFalse(self.transport.emit(self.target, 'working'))
        self.write.assert_not_called()

    def test_clear_without_children_forgets_binding(self):
        self.assertTrue(self.transport.emit(self.target, 'clear'))
        self.assertNotIn(self.target, self.transport.identities)
