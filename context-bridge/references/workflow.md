# Workflow Patterns

## Web LLM Round Trip

1. Generate a manifest:

```bash
context-bridge bundle <repo> --manifest-only -o manifest.md
```

2. Have the model name which files it needs.

3. If the model needs architecture context, generate a repository map:

```bash
context-bridge map <repo> --query "the task or bug description" -o repo-map.md
```

4. Generate a narrow bundle:

```bash
context-bridge select <repo> --task "the task or bug description" -o selected-context.md
```

If you already know the exact files, use `bundle` directly.

5. Scan before sharing broad context:

```bash
context-bridge scan <repo> --include "src/a.py,src/b.py"
```

6. Request SemPatch YAML, not rewritten files:

```text
Return only --- sempatch --- YAML blocks.
Each selector.rule must match exactly one AST node.
Use selector.anchor when needed.
Use op: create_file with content for new files.
```

7. Dry-run:

```bash
context-bridge apply answer.md --root <repo>
```

8. Write:

```bash
context-bridge apply answer.md --root <repo> --write
```

## Subagent Context

For subagents, prefer bundles over permanent full-context injection. A good sequence is:

- Give the subagent a manifest and the task.
- Give it a repository map when file ownership or symbol relationships matter.
- Have it request specific files or globs.
- Generate a second narrow bundle for those files.
- Have it emit SemPatch YAML or a review.

## Context Engineering Heuristics

Use these defaults:

- Manifest first for unknown repositories.
- Repository map second for unknown ownership, architecture, or symbol lookup.
- Playbook for ambiguous tasks where the agent needs a staged context plan.
- Include tests and config when behavior may change.
- Include docs only when wording or public API behavior matters.
- Keep generated context ephemeral.

## Profiles

Use `.context-bridge.toml` to store repeatable project defaults:

```toml
[profiles.default]
include = ["src/**/*.py", "tests/**/*.py", "pyproject.toml"]
ignore = ["**/snapshots/**"]
max_total_bytes = 1000000

[verify]
python = ["python", "-m", "ruff", "check", "--quiet"]
```

Command line flags override profile defaults.
