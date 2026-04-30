---
name: context-bridge
description: Pack selected project files into bounded model context and apply LLM-generated SEARCH/REPLACE patches safely. Use when working with web LLMs, subagents, MCP clients, or long-context review/edit workflows that need repository snapshots, file manifests, guarded patch application, dry-run diffs, or path-safe code changes outside a full IDE agent.
---

# Context Bridge

Use this skill to bridge between a local codebase and external LLMs or agents:

- Pack only the context needed for a question or edit.
- Ask the model for SEARCH/REPLACE patches with enough surrounding context to be unique.
- Dry-run the patch locally, inspect the unified diff, then write only after it matches.
- Prefer the MCP server when the client can call tools; prefer the CLI when copying text to/from a web model.

## Quick Commands

Run commands from this skill directory:

```bash
python scripts/context_bridge_cli.py bundle <repo> --include "src/**/*.py,README.md" --max-total-bytes 1000000 -o context.md
python scripts/context_bridge_cli.py map <repo> --query "bug in login flow" -o repo-map.md
python scripts/context_bridge_cli.py playbook <repo> --task "bug in login flow" -o playbook.md
python scripts/context_bridge_cli.py select <repo> --task "bug in login flow" -o selected-context.md
python scripts/context_bridge_cli.py scan <repo>
python scripts/context_bridge_cli.py apply answer.md --root <repo>
python scripts/context_bridge_cli.py apply answer.md --root <repo> --write
python scripts/context_bridge_cli.py mcp
```

Default patch application is a dry-run. Add `--write` only after reviewing the diff.

## Packing Strategy

Start narrow, then widen:

1. Use `--manifest-only` to inspect candidate files.
2. Use `map` to expose classes/functions/interfaces when the relevant files are unknown.
3. Include only relevant directories or globs.
4. Add contents with byte and file budgets.
5. Use `--line-numbers` only for discussion or diagnostics; do not require patches to depend on line numbers.

Useful examples:

```bash
python scripts/context_bridge_cli.py bundle . --manifest-only --format markdown
python scripts/context_bridge_cli.py map . --query "authentication middleware"
python scripts/context_bridge_cli.py bundle . --include "src/**/*.ts,src/**/*.vue,package.json" -o context.md
python scripts/context_bridge_cli.py bundle . --format xml --include "app/**/*.py,tests/**/*.py"
```

The bundle excludes common dependency/build/cache directories and secret-looking files by default.

## Patch Format

Ask the model to return one or more blocks in this exact shape:

```text
--- 文件路径：src/example.py ---
<<<<<<< SEARCH
old code with enough surrounding context
=======
new code
>>>>>>> REPLACE
```

For a new file, leave `SEARCH` empty:

```text
--- 文件路径：src/new_file.py ---
<<<<<<< SEARCH
=======
print("hello")
>>>>>>> REPLACE
```

SEARCH blocks must be unique in the target file. If the same block occurs multiple times, include more surrounding context instead of disabling uniqueness.

## MCP Usage

Start the MCP server:

```bash
python scripts/context_bridge_cli.py mcp
```

Expose this command to MCP-compatible clients as a stdio server. The server provides:

- `pack_context`: create bounded bundles with globs, extension filters, manifest-only mode, and budgets.
- `repo_map`: create a lightweight symbol map before packing full file contents.
- `context_playbook`: create a staged ACE-style plan for a task.
- `select_context_for_task`: select and bundle task-relevant context under a token budget.
- `scan_text_for_secrets`: check text before sending it to a model.
- `inspect_patches`: validate patch syntax without touching target files.
- `apply_patches`: dry-run or write SEARCH/REPLACE patches with root/path protection.
- `context-bridge://instructions`: short usage guidance as an MCP resource.

Set `CONTEXT_BRIDGE_ROOTS` to restrict allowed roots. Use the platform path separator for multiple roots.

## Profiles And Ignore Files

For repeated workflows, create `.context-bridge.toml` in the repository:

```toml
[profiles.default]
include = ["src/**/*.py", "tests/**/*.py", "pyproject.toml"]
exclude = ["**/fixtures/**"]
extensions = ["py", "md", "toml"]
max_total_bytes = 1000000
respect_gitignore = true

[profiles.frontend]
include = ["src/**/*.ts", "src/**/*.vue", "package.json"]
extensions = ["ts", "vue", "json"]
```

Use it with `--profile frontend`. `.gitignore` and `.contextbridgeignore` are respected by default.

## Model Calls

Use `ask` only when the user explicitly wants this skill to call an OpenAI-compatible chat API. Read credentials from environment variables instead of writing them to files:

```bash
CONTEXT_BRIDGE_BASE_URL=https://example.test/v1 CONTEXT_BRIDGE_API_KEY=... CONTEXT_BRIDGE_MODEL=gpt-5.5 \
python scripts/context_bridge_cli.py ask context.md -o answer.md
```

Do not commit or bundle API keys.

## When To Read References

- Read `references/workflow.md` for web-model and subagent workflow prompts.
- Read `references/ecosystem.md` when integrating with MCP clients, Codex skills, or other agent systems.
- Read `references/patch-format.md` when patch matching fails or when designing prompts for another model.
- Read `references/competitive-landscape.md` when choosing between Context Bridge and adjacent tools.
