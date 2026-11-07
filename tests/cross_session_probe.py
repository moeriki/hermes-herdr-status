"""Exercise the PTY writer from outside the target terminal's POSIX session."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('cross_session_transport', root / 'transport.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
address = json.loads(subprocess.check_output(['hc', 'run', '--bg', '--json', '--no-parent', '--no-notify', '--', sys.executable, '-c', 'input()'], text=True))['address']
try:
    transport = module.Transport()
    target = (address, '')
    for _ in range(50):
        identity = transport.bind(target)
        if identity:
            break
        time.sleep(.1)
    assert identity, 'Could not establish target identity'
    for state in ('idle', 'working', 'blocked', 'done', 'clear'):
        assert transport.emit(target, state), f'Failed external PTY write: {state}'
        for _ in range(50):
            actual = (transport.get(target).get('status') or {}).get('state')
            if actual == (None if state == 'clear' else state):
                break
            time.sleep(.05)
        else:
            raise AssertionError((state, actual))
    print(json.dumps({'ok': True, 'cross_session_states': ['idle', 'working', 'blocked', 'done', 'clear']}))
finally:
    subprocess.run(['hc', 'kill', address], check=True, capture_output=True)
    subprocess.run(['hc', 'rm', address], check=True, capture_output=True)
