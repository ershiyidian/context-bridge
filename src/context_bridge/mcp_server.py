"""MCP entry point for Context Bridge."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

from mcp.server.fastmcp import FastMCP

from .bundle import BundleOptions, create_bundle
from .patches import PatchOptions, apply_patch_text, format_apply_result, parse_patch_text
from .playbook import PlaybookOptions, create_playbook
from .repomap import RepoMapOptions, create_repo_map
from .safety import RootPolicy, parse_csv
from .schema import sempatch_schema_markdown
from .select import SelectOptions, select_context
from .secrets import scan_text
from .sempatch import summarize_patch


INSTRUCTIONS = """Context Bridge exposes bounded repository context packing and
transactional SemPatch application. Prefer repo_map or select_context_for_task
before packing full file contents. apply_patches is dry-run by default; set
write=true only after inspecting the diff. Patch input must be SemPatch YAML."""


def make_server(host: str = "127.0.0.1", port: int = 8000) -> FastMCP:
    mcp = FastMCP("context-bridge", instructions=INSTRUCTIONS, host=host, port=port)

    @mcp.tool(description="Create a bounded, provenance-rich context bundle from a workspace.")
    def pack_context(
        root: Annotated[str, "Workspace root. Must be under CONTEXT_BRIDGE_ROOTS when set."] = ".",
        include: Annotated[str, "Comma-separated glob patterns."] = "**/*",
        exclude: Annotated[str, "Comma-separated glob patterns to exclude."] = "",
        extensions: Annotated[str, "Comma-separated extensions."] = "",
        include_dirs: Annotated[str, "Comma-separated directory prefixes to include."] = "",
        exclude_dirs: Annotated[str, "Comma-separated directory names to exclude in addition to defaults."] = "",
        max_file_bytes: Annotated[int, "Per-file byte limit."] = 512 * 1024,
        max_total_bytes: Annotated[int, "Total byte budget."] = 2 * 1024 * 1024,
        max_files: Annotated[int, "Maximum number of files."] = 200,
        manifest_only: Annotated[bool, "Return only file metadata."] = False,
        line_numbers: Annotated[bool, "Prefix content lines with line numbers."] = False,
        output_format: Annotated[str, "markdown, xml, or jsonl."] = "markdown",
        fail_on_secrets: Annotated[bool, "Skip files with secret-like content."] = False,
        visual: Annotated[bool, "Append component screenshot/ARIA snapshots when available."] = False,
    ) -> str:
        policy = RootPolicy.from_env(default_root=Path.cwd())
        resolved_root = policy.resolve_root(root)
        default_excludes = BundleOptions(root=resolved_root).exclude_dirs
        extra_excludes = parse_csv((exclude_dirs,))
        result = create_bundle(
            BundleOptions(
                root=resolved_root,
                include_globs=parse_csv((include,)) or ("**/*",),
                exclude_globs=parse_csv((exclude,)),
                extensions=tuple(item.lower() for item in parse_csv((extensions,))),
                include_dirs=normalize_dir_filters(parse_csv((include_dirs,))),
                exclude_dirs=tuple(sorted(set(default_excludes).union(extra_excludes))),
                max_file_bytes=max_file_bytes,
                max_total_bytes=max_total_bytes,
                max_files=max_files,
                manifest_only=manifest_only,
                line_numbers=line_numbers,
                output_format=output_format,
                fail_on_secrets=fail_on_secrets,
                visual=visual,
            ),
            policy=policy,
        )
        return result.text

    @mcp.tool(description="Scan text for secret-like content before sending it to a model.")
    def scan_text_for_secrets(text: Annotated[str, "Text to scan."], path: Annotated[str, "Logical path."] = "input") -> str:
        findings = scan_text(path, text)
        if not findings:
            return "No secret-like content found."
        return "\n".join(f"{item.path}:{item.line} {item.kind} {item.preview}" for item in findings)

    @mcp.tool(description="Create a tree-sitter/PageRank repository map of important symbols.")
    def repo_map(
        root: Annotated[str, "Workspace root."] = ".",
        query: Annotated[str, "Task text used to rank relevant symbols."] = "",
        include: Annotated[str, "Comma-separated glob patterns to include."] = "**/*",
        exclude: Annotated[str, "Comma-separated glob patterns to exclude."] = "",
        extensions: Annotated[str, "Comma-separated extensions."] = "",
        include_dirs: Annotated[str, "Comma-separated directory prefixes to include."] = "",
        max_file_bytes: Annotated[int, "Per-file byte limit."] = 256 * 1024,
        max_files: Annotated[int, "Maximum files to inspect."] = 300,
        max_symbols_per_file: Annotated[int, "Maximum symbols retained per file."] = 24,
        max_total_symbols: Annotated[int, "Total symbol budget."] = 800,
        output_format: Annotated[str, "markdown or jsonl."] = "markdown",
    ) -> str:
        policy = RootPolicy.from_env(default_root=Path.cwd())
        resolved_root = policy.resolve_root(root)
        default_options = RepoMapOptions(root=resolved_root)
        return create_repo_map(
            RepoMapOptions(
                root=resolved_root,
                include_globs=parse_csv((include,)) or ("**/*",),
                exclude_globs=parse_csv((exclude,)),
                extensions=tuple(item.lower() for item in parse_csv((extensions,))) or default_options.extensions,
                include_dirs=normalize_dir_filters(parse_csv((include_dirs,))),
                query=query,
                max_file_bytes=max_file_bytes,
                max_files=max_files,
                max_symbols_per_file=max_symbols_per_file,
                max_total_symbols=max_total_symbols,
                output_format=output_format,
            ),
            policy=policy,
        ).text

    @mcp.tool(description="Create a staged context playbook for a task.")
    def context_playbook(
        task: Annotated[str, "Task or bug description."],
        root: Annotated[str, "Workspace root."] = ".",
        max_files: Annotated[int, "Maximum candidate files."] = 16,
        max_total_bytes: Annotated[int, "Suggested bundle byte budget."] = 1_000_000,
        include_tests: Annotated[bool, "Include related test files when found."] = True,
    ) -> str:
        policy = RootPolicy.from_env(default_root=Path.cwd())
        resolved_root = policy.resolve_root(root)
        return create_playbook(
            PlaybookOptions(root=resolved_root, task=task, max_files=max_files, max_total_bytes=max_total_bytes, include_tests=include_tests),
            policy=policy,
        ).text

    @mcp.tool(description="Select and bundle task-relevant local files within a token budget.")
    def select_context_for_task(
        task: Annotated[str, "Task or bug description."],
        root: Annotated[str, "Workspace root."] = ".",
        include: Annotated[str, "Comma-separated glob patterns to include."] = "**/*",
        exclude: Annotated[str, "Comma-separated glob patterns to exclude."] = "",
        extensions: Annotated[str, "Comma-separated extensions."] = "",
        max_files: Annotated[int, "Maximum selected files."] = 24,
        max_tokens: Annotated[int, "Token budget."] = 30_000,
        token_model: Annotated[str, "Tokenizer model hint."] = "gpt-5.5",
    ) -> str:
        policy = RootPolicy.from_env(default_root=Path.cwd())
        resolved_root = policy.resolve_root(root)
        return select_context(
            SelectOptions(
                root=resolved_root,
                task=task,
                include_globs=parse_csv((include,)) or ("**/*",),
                exclude_globs=parse_csv((exclude,)),
                extensions=tuple(item.lower() for item in parse_csv((extensions,))),
                max_files=max_files,
                max_tokens=max_tokens,
                token_model=token_model,
            ),
            policy=policy,
        ).text

    @mcp.tool(description="Parse and optionally apply SemPatch YAML blocks. Dry-run is the default.")
    def apply_patches(
        patch_text: Annotated[str, "Text containing --- sempatch --- YAML blocks."],
        root: Annotated[str, "Workspace root for relative patch paths."] = ".",
        write: Annotated[bool, "Actually write files. False means dry-run."] = False,
        create: Annotated[bool, "Allow create_file operations."] = True,
        verify: Annotated[bool, "Run configured verification hooks before commit."] = True,
        output_format: Annotated[str, "text or json."] = "text",
    ) -> str:
        policy = RootPolicy.from_env(default_root=Path.cwd())
        resolved_root = policy.resolve_root(root)
        result = apply_patch_text(
            patch_text,
            PatchOptions(root=resolved_root, dry_run=not write, create=create, verify=verify),
            policy=policy,
        )
        return format_apply_result(result, output_format=output_format)

    @mcp.tool(description="Validate SemPatch syntax without writing target files.")
    def inspect_sempatches(
        patch_text: Annotated[str, "Text containing SemPatch YAML blocks."],
        output_format: Annotated[str, "text or json."] = "text",
    ) -> str:
        patches = parse_patch_text(patch_text)
        data = [summarize_patch(item) for item in patches]
        if output_format == "json":
            return json.dumps(data, ensure_ascii=False, indent=2)
        return "\n".join(
            f"{item['file_path']}:{item['start_line']} op={item['op']} "
            f"selector={item['selector_kind']} create={item['creates_file']}"
            for item in data
        )

    @mcp.tool(description="Return the SemPatch JSON Schema used for output validation.")
    def sempatch_schema() -> str:
        return sempatch_schema_markdown()

    @mcp.resource(
        "context-bridge://instructions",
        name="Context Bridge Instructions",
        description="SemPatch format and usage guidance for web LLMs and agents.",
        mime_type="text/markdown",
    )
    def instructions() -> str:
        return (
            "# Context Bridge\n\n"
            "Use repo_map or manifest-only bundles first, then selected files. "
            "When proposing changes, return only SemPatch YAML blocks.\n\n"
            "```yaml\n"
            "--- sempatch ---\n"
            "file: src/example.py\n"
            "language: python\n"
            "op: replace\n"
            "selector:\n"
            "  rule:\n"
            "    pattern: |\n"
            "      def hello():\n"
            "        $$$BODY\n"
            "replacement: |\n"
            "  def hello():\n"
            "      return 'new'\n"
            "--- end sempatch ---\n"
            "```\n\n"
            "Selectors must match exactly one AST node. Use `op: create_file` with `content:` for new files."
        )

    return mcp


def normalize_dir_filters(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(value.strip("/\\").replace("\\", "/") for value in values if value.strip("/\\"))


def run(transport: str = "stdio", host: str = "127.0.0.1", port: int = 8000) -> None:
    make_server(host=host, port=port).run(transport=transport)  # type: ignore[arg-type]


if __name__ == "__main__":
    run()
