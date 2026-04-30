# Context Bridge


> **Why this exists.** As frontier LLMs keep extending their context windows and one-shot reasoning ability, the marginal value of wrapping every task in a multi-step *agent harness* is shrinking — for small-to-medium repositories, an agent loop often burns more tokens than it saves and dilutes the model's own global judgment. Context Bridge takes the opposite bet: give a strong long-context model the **right** slice of your repo, let it think once, and apply the result safely. It is a deliberately thin **context harness** — not an agent — designed to make web-based, subscription-tier chat UIs (ChatGPT, Claude, Gemini) viable for real codebase work. You keep the human-in-the-loop debugging ergonomics of a browser tab, while the tool handles the boring parts: bounded packing, secret scanning, task-aware selection, and guarded SEARCH/REPLACE patching. Think of it as the missing I/O layer between your filesystem and the chat box you already pay for.
Context Bridge is a local-first bridge between code repositories, web LLMs, MCP clients, and agent skills.

It helps you:

- select task-relevant context without a hosted index,
- pack bounded repository context with token estimates and secret scanning,
- ask OpenAI-compatible chat APIs when you choose to,
- apply LLM output through guarded SEARCH/REPLACE transactions,
- expose the same workflow through CLI, MCP, and a Codex/agent skill.

It is not trying to replace Repomix, Serena, Context7, Cursor, or Aider. Its narrow goal is the missing round trip:

```text
task -> select/map/playbook -> bundle -> model -> dry-run patch -> guarded write
```

## Install

From this repository:

```bash
python -m pip install -e .
```

Install optional integrations:

```bash
python -m pip install -e ".[all]"
```

Then run:

```bash
context-bridge --help
```

Without installing, use:

```bash
python context-bridge/scripts/context_bridge_cli.py --help
```

## Quick Start

Select task-relevant context:

```bash
context-bridge select . --task "fix auth token refresh" -o selected-context.md
```

Send the context to a web model, then dry-run its answer:

```bash
context-bridge apply answer.md --root .
```

Write only after reviewing the diff:

```bash
context-bridge apply answer.md --root . --write
```

## Common Commands

Create a manifest:

```bash
context-bridge bundle . --manifest-only
```

Create a repository symbol map:

```bash
context-bridge map . --query "login middleware"
```

Create a staged playbook:

```bash
context-bridge playbook . --task "fix login middleware" -o playbook.md
```

Scan before sharing context:

```bash
context-bridge scan . --include "src/**/*.py,tests/**/*.py"
```

Run the MCP server:

```bash
python -m pip install -e ".[mcp]"
context-bridge mcp
```

Call an OpenAI-compatible API:

```bash
python -m pip install -e ".[model,tokens]"
export CONTEXT_BRIDGE_BASE_URL="https://example.test/v1"
export CONTEXT_BRIDGE_API_KEY="..."
export CONTEXT_BRIDGE_MODEL="gpt-5.5"
context-bridge ask selected-context.md -o answer.md
```

Do not commit API keys. Prefer environment variables.

## Patch Format

Canonical format:

```text
--- 文件路径：src/example.py ---
<<<<<<< SEARCH
old code
=======
new code
>>>>>>> REPLACE
```

Rules:

- existing-file edits require non-empty `SEARCH`,
- new files use empty `SEARCH`,
- matches must be unique by default,
- apply is dry-run by default,
- writes are path-guarded, backed up, and atomic.

Simple unified diffs and fenced file blocks for new files are also accepted. See `context-bridge/references/patch-format.md`.

## Profiles

Create `.context-bridge.toml`:

```toml
[profiles.default]
include = ["src/**/*.py", "tests/**/*.py", "pyproject.toml"]
exclude = ["**/fixtures/**"]
extensions = ["py", "md", "toml"]
max_total_bytes = 1000000
respect_gitignore = true
```

Use it:

```bash
context-bridge bundle . --profile default -o context.md
```

## MCP Configuration

Example stdio config:

```json
{
  "mcpServers": {
    "context-bridge": {
      "command": "context-bridge",
      "args": ["mcp"],
      "env": {
        "CONTEXT_BRIDGE_ROOTS": "/path/to/repo"
      }
    }
  }
}
```

On Windows, separate multiple roots in `CONTEXT_BRIDGE_ROOTS` with semicolons.

## Skill

The `context-bridge/` directory is also an agent skill:

```text
context-bridge/
  SKILL.md
  scripts/
  references/
  agents/openai.yaml
```

The skill wrappers import the package from `src/` when run from this repository.

## Development

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
python -m compileall -q src context-bridge/scripts tests
```

Validate the skill when Codex skill tooling is available:

```bash
PYTHONUTF8=1 python /path/to/skill-creator/scripts/quick_validate.py context-bridge
```

## Security

Context Bridge is designed to reduce accidental file damage, not to sandbox untrusted code.

- Review diffs before `--write`.
- Set `CONTEXT_BRIDGE_ROOTS` for MCP use.
- Run `scan` or `bundle --fail-on-secrets` before sharing broad context.
- Do not pass API keys directly in prompts or checked-in files.

