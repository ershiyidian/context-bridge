# Ecosystem Integration

## Why Both MCP And Skill

MCP and skills solve different layers:

- MCP exposes live tools and resources to clients.
- A skill teaches the agent when and how to use those tools.
- The CLI remains useful for web LLMs and any environment without MCP.

Keep one shared implementation under `scripts/context_bridge/`. Treat CLI, MCP, and skill instructions as thin wrappers around that core.

## MCP Shape

The MCP server exposes:

- `pack_context(root, include, exclude, extensions, include_dirs, max_*)`
- `repo_map(root, query, include, exclude, extensions, max_*)`
- `context_playbook(task, root, max_files, max_total_bytes)`
- `inspect_patches(patch_text)`
- `apply_patches(patch_text, root, write=false, backup=true, create=true)`
- `context-bridge://instructions`

Use `CONTEXT_BRIDGE_ROOTS` to restrict roots:

```bash
CONTEXT_BRIDGE_ROOTS=/work/repo:/work/other python scripts/context_bridge_cli.py mcp
```

On Windows, separate multiple roots with semicolons.

## Skill Shape

`SKILL.md` stays small and procedural. Longer details live in `references/` so agents load them only when needed. This is deliberate progressive disclosure: metadata triggers the skill, `SKILL.md` gives the workflow, and scripts perform deterministic work.

## Compatibility Notes

The patch parser accepts these headers:

- `--- 文件路径：path ---`
- `--- file: path ---`
- `--- path: path ---`
- Markdown headings like `### path`

The recommended canonical format remains `--- 文件路径：path ---` because it is compact, language-neutral, and easy for web models to reproduce.

## ACE-Style Context Loop

Use context as an evolving artifact rather than a one-shot paste:

1. State the task.
2. Generate a playbook.
3. Build a repo map.
4. Pack only candidate files.
5. Ask the model to name missing files before widening.
6. Apply patches through dry-run, then write.

This keeps long-context models useful without making every turn carry the entire repository.
