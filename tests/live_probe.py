"""Exercise actual plugin discovery, lifecycle dispatch, context propagation and hc PTYs.
No model, network service, production config or other terminal is used/changed.
Run with: python3 tests/live_probe.py
"""
import json
import os
from pathlib import Path

import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def command(args):
    return subprocess.check_output(args, text=True, timeout=15)


def get(address):
    return json.loads(command(['hc', 'get', address, '--json']))


def wait_for(fn, description):
    until = time.monotonic() + 15
    while time.monotonic() < until:
        value = fn()
        if value:
            return value
        time.sleep(.1)
    raise AssertionError('Timed out: ' + description)


def main():
    addresses = []
    records = []
    runtime = json.loads(command(['hermes', '--print-runtime-command']))
    entry = "runpy.run_module('hermes_cli.main', run_name='__main__', alter_sys=True)"
    assert entry in runtime[-1], 'Unsupported runtime command shape'
    with tempfile.TemporaryDirectory(prefix='herdr-plugin-test-', dir=os.environ.get('TMPDIR')) as name:
        home = Path(name)
        # Bootstrap the installed dependency environment, then switch only plugin/config scope.
        runtime[-1] = runtime[-1].replace(entry,
            "os.environ['HERMES_HOME'] = " + repr(str(home)) + '; runpy.run_path(' +
            repr(str(ROOT / 'tests' / 'probe_child.py')) + ", run_name='__main__')")
        (home / 'plugins').mkdir()
        (home / 'plugins' / 'herdr-desktop-status').symlink_to(ROOT, target_is_directory=True)
        (home / 'config.yaml').write_text('plugins:\n  enabled:\n    - herdr-desktop-status\n')
        try:
            for _ in range(2):
                result = json.loads(command(['hc', 'run', '--bg', '--json', '--no-parent', '--no-notify',
                    '--', *runtime]))
                address = result['address']
                addresses.append(address)
                wait_for(lambda: 'READY' in command(['hc', 'read', address, '--lines', '12']), 'probe startup')

            def step(index, hook, state, **kwargs):
                address = addresses[index]
                sequence = len(records)
                command(['hc', 'send', '--force', address, json.dumps(dict(hook=hook, _probe_id=sequence, **kwargs))])
                wait_for(lambda: ('APPLIED ' + str(sequence)) in command(['hc', 'read', address, '--lines', '6']),
                         'hook application')
                wait_for(lambda: (get(address).get('status') or {}).get('state') == state,
                         address + ' -> ' + str(state))
                actual = get(address)
                assert state is None or actual['status']['app'] == 'hermes'
                records.append(dict(terminal=address, hook=hook, state=state))
                print(json.dumps(records[-1]), flush=True)

            step(0, 'on_session_start', 'idle')
            step(1, 'on_session_start', 'idle')
            step(0, 'pre_llm_call', 'working')
            assert get(addresses[1])['status']['state'] == 'idle', 'cross-terminal working leak'
            step(1, 'pre_llm_call', 'working')
            step(0, 'on_human_input_request', 'blocked', request_id='a', kind='clarify')
            assert get(addresses[1])['status']['state'] == 'working', 'cross-terminal blocked leak'
            step(0, 'on_human_input_request', 'blocked', request_id='b', kind='sudo')
            step(0, 'on_human_input_resolved', 'blocked', request_id='a', outcome='answered')
            step(0, 'on_human_input_resolved', 'working', request_id='b', outcome='timeout')
            step(0, 'pre_approval_request', 'working', surface='smart', command='redacted')
            step(0, 'pre_approval_request', 'blocked', command='probe-only', tool_call_id='tool')
            step(0, 'post_approval_response', 'working', command='redacted', tool_call_id='tool', choice='deny')
            step(0, 'on_session_end', 'done', completed=True)
            step(1, 'on_session_end', 'error', failed=True)
            step(0, 'on_session_reset', 'idle')
            step(0, 'pre_llm_call', 'working')
            step(0, 'on_session_end', 'idle', interrupted=True)
            step(0, 'on_session_finalize', None)
            step(1, 'on_session_finalize', None)
        except Exception:
            for address in addresses:
                print(json.dumps({key: get(address).get(key) for key in ('address', 'state', 'reported', 'status', 'records')}), flush=True)
                print(command(['hc', 'read', address, '--lines', '35']), flush=True)
            raise
        finally:
            for address in addresses:
                if get(address).get('state') == 'live':
                    subprocess.run(['hc', 'kill', address], check=True, capture_output=True)
                subprocess.run(['hc', 'rm', address], check=True, capture_output=True)
    print(json.dumps(dict(ok=True, transitions=len(records), distinct_terminals=len(addresses))))


if __name__ == '__main__':
    main()
