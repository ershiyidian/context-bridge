# Changelog

## 0.2.0

- BREAKING: replace legacy patch matching with SemPatch YAML.
- Add transactional prepare/commit writes with ShadowVFS and rollback records.
- Add NFC-normalized matching views for lossless span projection.
- Add tree-sitter/PageRank repository maps and selection by task signal.
- Add verification hooks from `.context-bridge.toml`.
- Add browser companion bridge with Chrome Native Messaging entry point and loopback HTTP fallback.
- Add optional visual snapshots through existing Storybook, Ladle, or Histoire projects plus Playwright.
- Add `migrate-old-patches` for one-time upgrade from legacy patch files.
- Remove the legacy chat command implementation and the old model client module.

## 0.1.0

- Initial open-source project structure.
- CLI, MCP server, and agent skill wrappers.
- Context selection guided by task signal.
- Repository map and staged playbook generation.
- Bounded context bundling with token estimates and secret scanning.
- Guarded legacy patch application in 0.1.x.
- OpenAI-compatible chat command in 0.1.x.
