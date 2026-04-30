# Security Policy

Report security issues privately before public disclosure.

## Supported Scope

Security-sensitive areas:

- path traversal and root escape prevention,
- MCP root restrictions,
- patch write behavior,
- secret scanning and bundle redaction behavior,
- accidental credential persistence.

## Non-Goals

Context Bridge does not sandbox arbitrary code execution. It does not make untrusted repositories safe to execute. It only limits its own file reads/writes and helps detect secret-like content before context sharing.

## Recommendations

- Use `CONTEXT_BRIDGE_ROOTS` for MCP deployments.
- Review dry-run output before `--write`.
- Run `context-bridge scan` before sharing large bundles.
- Use environment variables for API keys.
- Rotate any key pasted into chat, logs, issues, or commits.

