"""Model-free real-PTY integration probe, driven by tests/live_probe.py."""
import json
import os
from agent.session_client_env import client_env_scope
from hermes_cli.plugins import discover_plugins
from hermes_cli.lifecycle import invoke_hook

discover_plugins()
sid = 'herdr-probe-' + os.environ['HC_TERMINAL_ID']
print('READY', flush=True)
for line in __import__('sys').stdin:
    message = json.loads(line)
    sequence = message.pop('_probe_id')
    hook = message.pop('hook')
    with client_env_scope({'HC_TERMINAL_ID': os.environ['HC_TERMINAL_ID']}, local=True):
        invoke_hook(hook, session_id=sid, turn_id='test-turn', **message)
    print('APPLIED ' + str(sequence), flush=True)
    if hook == 'on_session_finalize':
        break
