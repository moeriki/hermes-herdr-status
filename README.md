# Hermes → Herdr status

User-owned interim OSC 7501 integration for Hermes 0.23 and local Herdr terminals.
A standalone Hermes plugin, not a modified Hermes checkout, frontend wrapper or Herdr mod.

## Behavior

- Gateway lifecycle hooks report working, successful completion, error and interruption.
- Clarify/password requests and command approvals report blocked; nested waits remain blocked until all resolve.
- Each top-level session uses its own session-bound local `HC_TERMINAL_ID` and optional `HC_SESSION`. It never borrows the gateway's terminal identity.
- Auxiliary sessions do not overwrite the parent terminal's status.
- A two-second presence check supplies initial idle and exit cleanup only. It does not guess turn state from screen content or process activity.
- Discovery is limited to the plugin's Hermes profile. It recognizes ordinary `hermes` launches and the official bootstrap CLI; custom wrappers can acquire a route through their first real lifecycle event.
- Writes go directly to the selected terminal's verified local PTY, after resolving its root PID through `hc`. The gateway's own controlling terminal is never used.
- Approval correlation prefers request/tool identities rather than redacted display commands. Automated smart-policy evaluation is not reported as a human wait; an escalated human request is.
- Cleanup refuses an unscoped clear while child records or another app own the terminal. Presence retries deferred cleanup; process exit makes cleanup best-effort.

## Install

Requires Hermes 0.23's lifecycle/human-input hooks, `hc`, and a local POSIX PTY (tested on macOS). No Windows or remote/SSH PTY support is claimed.

Install the repository through `hermes plugins install <repository-url>`, then enable `herdr-desktop-status`.
The plugin intentionally retains the community plugin's name, so it replaces that plugin rather than running two reporters.
Back up the previous plugin first. Do not enable this alongside the old local frontend patch or another Herdr reporter.

Append `HC_TERMINAL_ID` and `HC_SESSION` to `terminal.client_env_passthrough` without discarding existing entries.
New CLI connections must carry those values; an existing session's captured environment is not retroactively rewritten.
The plugin deliberately ignores remote/unbound environments, browser-only chats and auxiliary agents.

Hermes's running backend must reload the updated plugin. Prefer its supported plugin reload control over a shared-backend restart. A plugin validation result does not prove a running backend has reloaded it.

Compatibility caveat: session-local routing currently imports `agent.session_client_env.tool_env`, an internal Hermes API. Validation flags this; no equivalent public plugin API was found in the installed runtime. This is a private integration, not a claim of catalog compliance or future-version stability. If that import is unavailable the reporter fails closed and never falls back to the gateway's environment.

## Verify

From the repository:

    hermes --run-module unittest discover -s tests -v
    hermes plugins validate . --json
    hermes plugins doctor . --ci
    python3 tests/live_probe.py
    python3 tests/cross_session_probe.py

The live probe creates and removes only its own two disposable hc terminals and isolated plugin/config scope. It invokes the real Hermes plugin loader and lifecycle dispatcher, propagates local client context, and reads back real OSC-derived terminal states. It uses no model or production gateway restart. Its 18 transitions cover concurrent isolation, nested waits, smart escalation, approval display redaction, completion/error/interruption, reset and cleanup.

This is transport/dispatcher integration coverage, not proof that every future Hermes frontend emits every expected hook. A fresh CLI turn through the installed gateway is the final installation smoke test.

The cross-session probe verifies the PTY writer from a separate POSIX session. On macOS, foreground-job verification uses `ps -o tpgid=`: `tcgetpgrp()` cannot inspect another session's controlling terminal. Presence resolves `hc ls` summaries through `hc get` before examining launch metadata.

On the installed macOS Hermes 0.23.0 runtime, a fresh CLI smoke test verified startup idle, working and done with the actual model reply, followed by a real clarification tool cycle (working → blocked → working → done). This does not establish remote, Windows or every frontend's cancellation behavior.

## Recovery and native support

Disable this plugin and restore its backed-up predecessor to roll back. No Hermes core files need changing.
Keep the original source patch recoverably stashed, not reapplied alongside the plugin.
The separate native-support watcher is notification-only; neither this plugin nor that watcher upgrades Hermes or removes workarounds automatically. Remove the plugin only after the installed native implementation has been tested, not merely when a PR merges.

## Provenance

This is a new implementation, informed by the public integration discussion and the community reporter:

- https://github.com/herdrdev/herdr-app/issues/98#issuecomment-6515232341
- https://github.com/herdrdev/herdr-app/issues/358
- https://github.com/steven-terrana/hermes-herdr-plugin
- https://github.com/NousResearch/hermes-agent/pull/140837

The community callback pattern is useful, but directly writing the plugin process's `/dev/tty` does not identify a remote frontend when hooks execute in a shared gateway. This implementation instead uses explicit session-bound routing and local PTY verification.

Official Hermes documentation: https://hermes-agent.nousresearch.com/docs/

MIT license; see LICENSE.

## Changes

main is protected: changes go through a pull request with one approval. No direct or force push.
