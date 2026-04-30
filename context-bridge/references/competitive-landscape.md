# Competitive Landscape

Use this reference when deciding whether Context Bridge should pack, select, patch, or delegate to another tool.

## Categories

| Category | Examples | Strength | Context Bridge stance |
| --- | --- | --- | --- |
| Repository packers | Repomix, Code2Prompt, Gitingest | Produce LLM-ready repository text with token counts and templates | Do not compete on raw packing breadth; focus on round-trip patch safety and staged workflows |
| Semantic code agents/MCP | Serena, IDE/LSP tools | Symbol-level navigation, references, refactors | Stay lightweight and local; add task selection, not full LSP |
| Codebase context engines | Sourcegraph Cody, Continue, Cursor | Indexed retrieval, embeddings, code search integration | Provide no-index `select` for portable CLI/web use |
| Filesystem MCP | official filesystem servers | General read/write/list/edit operations | Prefer guarded SEARCH/REPLACE transactions over raw writes |
| Documentation MCP | Context7, docs MCPs, llms.txt ecosystems | Fresh external library docs | Complement them; Context Bridge handles local repo context and patch application |
| Full coding agents | Aider, Codex, Claude Code, Cursor | Plan, edit, test end-to-end | Interoperate; Context Bridge is a context/patch bridge, not a full agent |

## Distinctive Surface

Context Bridge should remain strongest at:

- Staged context: manifest -> repo map -> task select -> bundle -> patch.
- Web-model round trip: produce files humans can paste and apply responses safely.
- Patch transaction safety: root guard, dry-run, unique match, atomic write, backup.
- Multi-protocol packaging: CLI, MCP, and Skill share one core.
- Local-first operation without embeddings, hosted indexing, or language servers.

Avoid spending effort on:

- Becoming a full semantic refactoring engine.
- Replacing documentation retrieval MCPs.
- Reimplementing complete git hosting ingestion.
- Raw filesystem editing without patch provenance.

