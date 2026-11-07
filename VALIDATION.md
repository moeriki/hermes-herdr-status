# Validation record

Runtime: local macOS, Hermes 0.23.0, Herdr core (`hc`). This is a local validation record, not a claim of hosted CI coverage.

## Automated checks

- `hermes --run-module unittest discover -s tests -q`: 35 tests passed.
- `python3 tests/live_probe.py`: 18 real-PTY transitions passed across two terminals using the actual plugin loader and hook dispatcher; no model calls.
- `python3 tests/cross_session_probe.py`: idle, working, blocked, done and clear passed when emitted from outside the terminal's POSIX session.
- `hermes plugins validate . --json`: passed, with the documented private `agent.session_client_env.tool_env` import warning.
- `hermes plugins doctor . --ci`: discovery, manifest, import and registration passed; 10 hooks, no tools.

## Installed gateway smoke

The plugin was installed and the running gateway acknowledged a supported plugin hot-reload. No gateway restart or new core patch was used.

A newly launched `hermes chat --cli --ignore-rules --source tool` in a disposable local core terminal passed:

1. Startup: reported Hermes idle without a turn or manual OSC seeding.
2. A model turn: working → done, then verification that the expected response appeared separately from its echoed prompt.
3. An actual clarification tool invocation: working → blocked → working → done, with an answer supplied to the disposable terminal and the final response verified.

Only owned test terminals were controlled and removed. No browser-only/remote frontend status support is claimed. Cancellation, failures, nested waits, approval correlation and concurrent isolation have dispatcher/PTY or unit coverage; they were not all repeated through model-driven production frontends.

## Production-specific regressions fixed

- macOS `tcgetpgrp()` returns ENOTTY for another POSIX session's terminal, even though same-terminal probes pass. Foreground-job verification now uses `ps -o tpgid=` with the pinned PID, PTY device and ownership checks retained.
- `hc ls --json` supplies summaries without process arguments or foreground details. Presence now obtains full metadata using `hc get` before recognizing a frontend.

The earlier original frontend patch remains a separate recoverable fallback, not part of this repository or a second active reporter. The native-support watcher remains notification-only.
