# Contributing

Contributions should preserve the project's main boundary: Context Bridge is a local-first
context and patch bridge, not a full IDE agent.

## Setup

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
```

## Guidelines

- Keep core logic in `src/context_bridge/`.
- Keep `context-bridge/` as a thin skill wrapper and references directory.
- Prefer deterministic local behavior over remote services.
- Add tests for path safety, SemPatch behavior, transaction safety, token/secret behavior,
  and CLI output.
- Do not commit real API keys, prompts containing secrets, or generated context bundles.

## Before Opening A PR

```bash
python -m unittest discover -s tests -v
python -m compileall -q src context-bridge/scripts tests
context-bridge scan . --include "src/**/*.py,tests/**/*.py"
```

