# Workflow Patterns

## Web LLM Round Trip

1. Generate a manifest:

```bash
python scripts/context_bridge_cli.py bundle <repo> --manifest-only -o manifest.md
```

2. Ask the web model which files it needs.
3. If the model needs architecture context, generate a repository map:

```bash
python scripts/context_bridge_cli.py map <repo> --query "the task or bug description" -o repo-map.md
```

4. Generate a narrow bundle:

For task-aware automatic selection, use:

```bash
python scripts/context_bridge_cli.py select <repo> --task "the task or bug description" -o selected-context.md
```

Then widen manually only if the model asks for specific missing paths.

Manual bundle command:

```bash
python scripts/context_bridge_cli.py bundle <repo> --include "src/a.py,src/b.py,tests/**/*.py" -o context.md
```

5. Scan before sharing broad context:

```bash
python scripts/context_bridge_cli.py scan <repo> --include "src/a.py,src/b.py"
```

6. Ask for patches, not whole rewritten files:

```text
Return only SEARCH/REPLACE blocks. Use the exact file header format.
Make every SEARCH block unique by including surrounding unchanged code.
Do not use line numbers as the basis for edits.
For new files, leave SEARCH empty.
```

7. Dry-run:

```bash
python scripts/context_bridge_cli.py apply answer.md --root <repo>
```

8. Write:

```bash
python scripts/context_bridge_cli.py apply answer.md --root <repo> --write
```

## Subagent Context

For subagents, prefer bundles over permanent full-context injection. A good sequence is:

- Give the subagent a manifest and the task.
- Give it a repository map when file ownership or symbol relationships matter.
- Ask it to request specific files or globs.
- Generate a second narrow bundle for those files.
- Ask it to emit SEARCH/REPLACE patches or a review.

This preserves the main conversation context while still allowing long-context sweeps when the task benefits from them.

## Context Engineering Heuristics

Use these defaults:

- Manifest first for unknown repositories.
- Repository map second for unknown ownership, architecture, or symbol lookup.
- Playbook for ambiguous tasks where the agent needs a staged context plan.
- Include tests and config when behavior may change.
- Include docs only when wording or public API behavior matters.
- Use `--max-total-bytes` as the primary context budget.
- Avoid line numbers in patches; line numbers drift and many models miscount.
- Keep generated context ephemeral. Do not paste broad bundles into every follow-up unless the task still needs them.

## Profiles

Use `.context-bridge.toml` to store repeatable project defaults:

```toml
[profiles.default]
include = ["src/**/*.py", "tests/**/*.py", "pyproject.toml"]
ignore = ["**/snapshots/**"]
max_total_bytes = 1000000

[profiles.docs]
include = ["docs/**/*.md", "README.md"]
extensions = ["md"]
manifest_only = false
```

Command line flags override profile defaults.
