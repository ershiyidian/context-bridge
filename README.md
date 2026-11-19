# Context Bridge

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](pyproject.toml)
[![MCP](https://img.shields.io/badge/MCP-Server%20%26%20CLI-0f766e.svg)](pyproject.toml)

Context Bridge is a local-first context and patch pipeline connecting source repositories to external LLMs, MCP clients, and browser assistants. It packs token-bounded repository context using tree-sitter and PageRank symbol graphs, and applies structured AST-matched edits (`SemPatch`) inside a verification-gated transaction layer.

```mermaid
flowchart LR
    R["Local Repo"] --> P["AST & PageRank<br/>Context Pack"]
    P --> M["LLM / MCP /<br/>Browser Bridge"]
    M --> S["SemPatch<br/>YAML"]
    S --> V["AST Match &<br/>Verify Hooks"]
```

## Capabilities

- **Bounded Context Packing**: Assemble repository bundles with explicit manifests, byte budgets, secret scanning, and component snapshots.
- **Structural Repo Maps**: Rank files and symbols via tree-sitter definitions and cross-file reference PageRank scores.
- **Task-Scoped Selection**: Select relevant files and staged execution playbooks within a target token budget.
- **Transactional AST Patching**: Validate and apply `SemPatch` YAML blocks against unique AST nodes with atomic prepare/commit semantics.
- **Multi-Surface Interfaces**: Expose identical primitives across CLI commands, an MCP server, agent skills, and a Chrome MV3 companion extension.

## Installation

```bash
python -m pip install -e .
python -m pip install -e ".[mcp,visual]"
```

## Quick Start

Generate a ranked repository map:

```bash
context-bridge map . --query "fix login token refresh" -o repo-map.md
```

Select a token-bounded context bundle:

```bash
context-bridge select . --task "fix login token refresh" -o selected-context.md
```

Create a staged task playbook:

```bash
context-bridge playbook . --task "fix login token refresh" -o playbook.md
```

Preview and apply a `SemPatch` response:

```bash
context-bridge apply answer.md --root .
context-bridge apply answer.md --root . --write
```

Convert legacy patch files to `SemPatch`:

```bash
context-bridge migrate-old-patches legacy-answer.md -o answer.sempatch.md
```

## SemPatch Format

Edits are expressed as structured YAML blocks matched directly against the target language AST:

```yaml
--- sempatch ---
file: src/example.py
language: python
op: replace
selector:
  rule:
    pattern: |
      def hello():
        $$$BODY
replacement: |
  def hello():
      return "updated"
--- end sempatch ---
```

Use `op: create_file` with `content:` to add new files. Each patch validates schema conformance, resolves an unambiguous AST match, and commits atomically once verification succeeds.

## MCP Server

```bash
context-bridge mcp
```

Available MCP tools: `pack_context`, `repo_map`, `context_playbook`, `select_context_for_task`, `scan_text_for_secrets`, `inspect_sempatches`, `apply_patches`, and `sempatch_schema`.

## Browser Companion

The `extension/` directory provides a Chrome MV3 companion so web-based LLM sessions can read packed repository context and return patches directly to the local workspace via Chrome Native Messaging (`com.context_bridge.native_host`) or the loopback HTTP service:

```bash
context-bridge ext native-manifest --extension-id <installed-extension-id> --output native-host.json
context-bridge ext serve
```

## Verification Hooks

Configure post-patch verification commands in `.context-bridge.toml`:

```toml
[verify]
typescript = ["pnpm", "exec", "tsc", "--noEmit"]
python = ["python", "-m", "ruff", "check", "--quiet"]
rust = ["cargo", "check", "--quiet"]
```

`apply --write` executes configured hooks automatically before committing changes (`--no-verify` skips hook execution during exploratory dry runs).

## Component Snapshots

`bundle --visual` captures rendered UI states from an existing Storybook, Ladle, or Histoire server via Playwright and attaches coverage metadata to the bundle manifest:

```toml
[visual]
explorer = "storybook"
command = ["npm", "run", "storybook", "--", "--ci", "--port", "6006"]
url = "http://127.0.0.1:6006"
timeout_seconds = 45
```

## Testing

```bash
python -m unittest discover -s tests -v
python -m compileall -q src tests
```
