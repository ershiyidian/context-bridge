# Competitive Landscape

Use this reference when deciding whether Context Bridge should pack, select, patch, or delegate
to another tool.

## Categories

| Category | Examples | Strength | Context Bridge stance |
| --- | --- | --- | --- |
| Repository packers | Repomix, Code2Prompt, Gitingest | Produce LLM-ready repository text with token counts and templates | Compete on staged context plus round-trip safety |
| Semantic code agents/MCP | Serena, IDE/LSP tools | Symbol-level navigation, references, refactors | Stay local and portable; select via reference graphs |
| Codebase context engines | Sourcegraph Cody, Continue, Cursor | Indexed retrieval and embeddings | Provide no-index `select` for portable CLI/web use |
| Filesystem MCP | official filesystem servers | General read/write/list/edit operations | Prefer guarded SemPatch transactions over raw writes |
| Documentation MCP | Context7, docs MCPs, llms.txt ecosystems | Fresh external library docs | Complement them; Context Bridge handles local repo context |
| Full coding agents | Aider, Codex, Claude Code, Cursor | Plan, edit, test end-to-end | Interoperate; Context Bridge is a context/patch bridge |

## Distinctive Surface

Context Bridge should remain strongest at:

- Staged context: manifest -> repo map -> task select -> bundle -> SemPatch.
- Web-model round trip: produce files humans can paste and apply responses safely.
- Transaction safety: root guard, dry-run, atomic commit, verification hooks.
- Multi-protocol packaging: CLI, MCP, skill, browser companion.
- Local-first operation without hosted indexing or external embeddings.

Avoid spending effort on:

- Building private replacements for ast-grep, tree-sitter, Storybook/Ladle/Histoire, Playwright,
  or browser native messaging patterns.
- Becoming a full semantic refactoring engine in the IDE sense.
- Replacing documentation retrieval MCPs.
- Reimplementing complete git hosting ingestion.
- Raw filesystem editing without patch provenance.
