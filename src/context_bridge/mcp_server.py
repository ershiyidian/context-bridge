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
from .select import SelectOptions, select_context
from .secrets import scan_text


INSTRUCTIONS = """Context Bridge exposes bounded repository context packing and guarded
SEARCH/REPLACE patch application. Prefer pack_context with narrow include globs before
requesting a large bundle. apply_patches is dry-run by default; set write=true only after
the proposed diff is inspected."""


def make_server(host: str = "127.0.0.1", port: int = 8000) -> FastMCP:
    mcp = FastMCP("context-bridge", instructions=INSTRUCTIONS, host=host, port=port)

    @mcp.tool(
        description=(
            "Create a bounded, provenance-rich context bundle from a workspace. "
            "Use include/exclude globs, extension filters, and byte budgets to avoid "
            "dumping unnecessary files into model context."
        )
    )
    def pack_context(
        root: Annotated[str, "Workspace root. Must be under CONTEXT_BRIDGE_ROOTS when that env var is set."] = ".",
        include: Annotated[str, "Comma-separated glob patterns, e.g. 'src/**/*.py,README.md'."] = "**/*",
        exclude: Annotated[str, "Comma-separated glob patterns to exclude."] = "",
        extensions: Annotated[str, "Comma-separated extensions, e.g. 'py,md,json'. Empty means common text files."] = "",
        include_dirs: Annotated[str, "Comma-separated directory prefixes to include."] = "",
        exclude_dirs: Annotated[str, "Comma-separated directory names to exclude in addition to defaults."] = "",
        max_file_bytes: Annotated[int, "Per-file byte limit."] = 512 * 1024,
        max_total_bytes: Annotated[int, "Total byte budget."] = 2 * 1024 * 1024,
        max_files: Annotated[int, "Maximum number of files."] = 200,
        manifest_only: Annotated[bool, "Return only file metadata, not contents."] = False,
        line_numbers: Annotated[bool, "Prefix file content lines with line numbers for discussion."] = False,
        output_format: Annotated[str, "markdown, xml, or jsonl."] = "markdown",
        fail_on_secrets: Annotated[bool, "Skip files with secret-like content."] = False,
    ) -> str:
        policy = RootPolicy.from_env(default_root=Path.cwd())
        resolved_root = policy.resolve_root(root)
        default_excludes = BundleOptions(root=resolved_root).exclude_dirs
        extra_excludes = parse_csv((exclude_dirs,))
        options = BundleOptions(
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
        )
        result = create_bundle(options, policy=policy)
        return result.text

    @mcp.tool(description="Scan text for secret-like content before sending it to a model.")
    def scan_text_for_secrets(
        text: Annotated[str, "Text to scan."],
        path: Annotated[str, "Logical path/name for reporting."] = "input",
    ) -> str:
        findings = scan_text(path, text)
        if not findings:
            return "No secret-like content found."
        return "\n".join(f"{item.path}:{item.line} {item.kind} {item.preview}" for item in findings)

    @mcp.tool(
        description=(
            "Create a lightweight repository map of important symbols. Use this before "
            "packing full file contents when the relevant files are unknown."
        )
    )
    def repo_map(
        root: Annotated[str, "Workspace root. Must be under CONTEXT_BRIDGE_ROOTS when that env var is set."] = ".",
        query: Annotated[str, "Task text used to rank relevant symbols."] = "",
        include: Annotated[str, "Comma-separated glob patterns to include."] = "**/*",
        exclude: Annotated[str, "Comma-separated glob patterns to exclude."] = "",
        extensions: Annotated[str, "Comma-separated extensions. Empty means common source languages."] = "",
        include_dirs: Annotated[str, "Comma-separated directory prefixes to include."] = "",
        max_file_bytes: Annotated[int, "Per-file byte limit."] = 256 * 1024,
        max_files: Annotated[int, "Maximum number of files to inspect."] = 300,
        max_symbols_per_file: Annotated[int, "Maximum symbols retained per file."] = 24,
        max_total_symbols: Annotated[int, "Total symbol budget."] = 800,
        output_format: Annotated[str, "markdown or jsonl."] = "markdown",
    ) -> str:
        policy = RootPolicy.from_env(default_root=Path.cwd())
        resolved_root = policy.resolve_root(root)
        default_options = RepoMapOptions(root=resolved_root)
        options = RepoMapOptions(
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
        )
        return create_repo_map(options, policy=policy).text

    @mcp.tool(
        description=(
            "Create a staged context playbook for a task: map first, candidate files, "
            "bundle command, model prompt, and dry-run/apply commands."
        )
    )
    def context_playbook(
        task: Annotated[str, "Task or bug description used to choose candidate files."],
        root: Annotated[str, "Workspace root."] = ".",
        max_files: Annotated[int, "Maximum candidate files."] = 16,
        max_total_bytes: Annotated[int, "Suggested bundle byte budget."] = 1_000_000,
        include_tests: Annotated[bool, "Include related test files when found."] = True,
    ) -> str:
        policy = RootPolicy.from_env(default_root=Path.cwd())
        resolved_root = policy.resolve_root(root)
        return create_playbook(
            PlaybookOptions(
                root=resolved_root,
                task=task,
                max_files=max_files,
                max_total_bytes=max_total_bytes,
                include_tests=include_tests,
            ),
            policy=policy,
        ).text

    @mcp.tool(
        description=(
            "Select and bundle task-relevant local files within a token budget. "
            "Returns rationale plus a ready-to-send context bundle."
        )
    )
    def select_context_for_task(
        task: Annotated[str, "Task or bug description."],
        root: Annotated[str, "Workspace root."] = ".",
        include: Annotated[str, "Comma-separated glob patterns to include."] = "**/*",
        exclude: Annotated[str, "Comma-separated glob patterns to exclude."] = "",
        extensions: Annotated[str, "Comma-separated extensions. Empty means common text files."] = "",
        max_files: Annotated[int, "Maximum selected files."] = 24,
        max_tokens: Annotated[int, "Token budget for selected file contents."] = 30_000,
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

    @mcp.tool(
        description=(
            "Parse and optionally apply SEARCH/REPLACE patch blocks. Dry-run is the default. "
            "The tool rejects paths outside the allowed root and rejects ambiguous repeated matches."
        )
    )
    def apply_patches(
        patch_text: Annotated[str, "Markdown text containing file headers and SEARCH/REPLACE blocks."],
        root: Annotated[str, "Workspace root for relative patch paths."] = ".",
        write: Annotated[bool, "Actually write files. False means dry-run."] = False,
        backup: Annotated[bool, "Create backups under .context-bridge/backups when writing."] = True,
        create: Annotated[bool, "Allow creating new files when SEARCH is empty."] = True,
        fuzzy: Annotated[bool, "Allow line-ending/trailing-whitespace tolerant matching."] = True,
        require_unique: Annotated[bool, "Reject SEARCH blocks that match more than once."] = True,
        output_format: Annotated[str, "text or json."] = "text",
    ) -> str:
        policy = RootPolicy.from_env(default_root=Path.cwd())
        resolved_root = policy.resolve_root(root)
        result = apply_patch_text(
            patch_text,
            PatchOptions(
                root=resolved_root,
                dry_run=not write,
                backup=backup,
                create=create,
                fuzzy=fuzzy,
                require_unique=require_unique,
            ),
            policy=policy,
        )
        return format_apply_result(result, output_format=output_format)

    @mcp.tool(description="Validate patch syntax without reading or writing target files.")
    def inspect_patches(
        patch_text: Annotated[str, "Markdown text containing SEARCH/REPLACE patch blocks."],
        output_format: Annotated[str, "text or json."] = "text",
    ) -> str:
        patches = parse_patch_text(patch_text)
        data = [
            {
                "file_path": item.file_path,
                "start_line": item.start_line_in_source,
                "search_chars": len(item.search_block),
                "replace_chars": len(item.replace_block),
                "creates_file": not item.search_block.strip(),
            }
            for item in patches
        ]
        if output_format == "json":
            return json.dumps(data, ensure_ascii=False, indent=2)
        return "\n".join(
            f"{item['file_path']}:{item['start_line']} "
            f"search={item['search_chars']} replace={item['replace_chars']} create={item['creates_file']}"
            for item in data
        )

    @mcp.resource(
        "context-bridge://instructions",
        name="Context Bridge Instructions",
        description="Patch format and usage guidance for web LLMs and agents.",
        mime_type="text/markdown",
    )
    def instructions() -> str:
        return (
            "# Context Bridge\n\n"
            "Use repo_map or manifest-only first, then selected directories/extensions, "
            "then full content only for files that matter.\n\n"
            "Patch format:\n\n"
            "```text\n"
            "--- 文件路径：src/example.py ---\n"
            "<<<<<<< SEARCH\n"
            "old code\n"
            "=======\n"
            "new code\n"
            ">>>>>>> REPLACE\n"
            "```\n\n"
            "For new files, leave SEARCH empty. Keep SEARCH blocks large enough to be unique."
        )

    return mcp


def normalize_dir_filters(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(value.strip("/\\").replace("\\", "/") for value in values if value.strip("/\\"))


def run(transport: str = "stdio", host: str = "127.0.0.1", port: int = 8000) -> None:
    make_server(host=host, port=port).run(transport=transport)  # type: ignore[arg-type]


if __name__ == "__main__":
    run()
