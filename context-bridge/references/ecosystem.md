# Ecosystem Integration

## Why Both MCP And Skill

MCP and skills solve different layers:

- MCP exposes live tools and resources to clients.
- A skill teaches the agent when and how to use those tools.
- The CLI remains useful for web LLMs and any environment without MCP.

Keep one shared implementation under `src/context_bridge/`. Treat CLI, MCP, and skill
instructions as thin wrappers around that core.

## MCP Shape

The MCP server exposes:

- `pack_context`
- `repo_map`
- `context_playbook`
- `select_context_for_task`
- `scan_text_for_secrets`
- `inspect_sempatches`
- `apply_patches`
- `sempatch_schema`
- `context-bridge://instructions`

## Reused Open-Source Building Blocks

Do not grow private implementations when an established project already owns the problem:

- AST matching and rewrites: `ast-grep` / `ast-grep-py`.
- Parser coverage: `tree-sitter-language-pack`.
- Graph ranking: `networkx`.
- Browser local bridge patterns: Chrome Native Messaging and existing browser MCP projects such
  as `mcp-chrome`, `webpage-mcp`, and BrowserMCP.
- Frontend component rendering: existing Storybook, Ladle, or Histoire in the target project.
- Screenshot and ARIA extraction: Playwright.

Context Bridge should remain the adapter and safety boundary around these tools.

## Skill Shape

`SKILL.md` stays small and procedural. Longer details live in `references/` so agents load them
only when needed.

## Compatibility Notes

The patch surface now uses SemPatch YAML blocks:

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

## ACE-Style Context Loop

Use context as an evolving artifact rather than a one-shot paste:

1. State the task.
2. Generate a playbook.
3. Build a repo map.
4. Pack only candidate files.
5. Request SemPatch YAML from the model.
6. Apply patches through dry-run, then write.
