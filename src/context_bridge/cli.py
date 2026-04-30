"""Command line interface for Context Bridge."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .bundle import BundleOptions, create_bundle
from .config import bool_value, int_value, list_value, load_profile, str_value
from .model_client import chat_text, options_from_env
from .patches import PatchOptions, apply_patch_text, format_apply_result
from .playbook import PlaybookOptions, create_playbook
from .repomap import RepoMapOptions, create_repo_map
from .safety import RootPolicy, parse_csv
from .select import SelectOptions, select_context
from .secrets import scan_text
from .tokens import count_tokens


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="context-bridge",
        description="Pack bounded repository context and apply LLM search/replace patches.",
    )
    parser.add_argument("--version", action="version", version=f"context-bridge {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    bundle = subparsers.add_parser("bundle", help="Create a bounded context bundle")
    bundle.add_argument("root", nargs="?", default=".", help="Workspace root to scan")
    bundle.add_argument("--profile", default="default", help="Profile from .context-bridge.toml")
    bundle.add_argument("-o", "--output", help="Write bundle to this file instead of stdout")
    bundle.add_argument(
        "--format",
        choices=("markdown", "xml", "jsonl"),
        default="markdown",
        help="Output format",
    )
    bundle.add_argument("--include", action="append", help="Glob(s) to include; comma-separated is accepted")
    bundle.add_argument("--exclude", action="append", help="Glob(s) to exclude; comma-separated is accepted")
    bundle.add_argument("--ignore", action="append", help="Extra gitignore-style pattern(s)")
    bundle.add_argument("--ext", action="append", help="Extension(s) to include, for example py,ts,md")
    bundle.add_argument("--include-dir", action="append", help="Directory prefix(es) to include")
    bundle.add_argument("--exclude-dir", action="append", help="Directory name(s) to exclude")
    bundle.add_argument("--max-file-bytes", type=int, default=512 * 1024)
    bundle.add_argument("--max-total-bytes", type=int, default=2 * 1024 * 1024)
    bundle.add_argument("--max-files", type=int, default=200)
    bundle.add_argument("--allow-hidden", action="store_true")
    bundle.add_argument("--follow-symlinks", action="store_true")
    bundle.add_argument("--no-gitignore", action="store_true", help="Do not read .gitignore/.contextbridgeignore")
    bundle.add_argument("--line-numbers", action="store_true")
    bundle.add_argument("--manifest-only", action="store_true")
    bundle.add_argument("--no-default-secret-excludes", action="store_true")
    bundle.add_argument("--token-model", default="gpt-5.5")
    bundle.add_argument("--no-secret-scan", action="store_true")
    bundle.add_argument("--fail-on-secrets", action="store_true")

    repo_map = subparsers.add_parser("map", help="Create a lightweight repository symbol map")
    repo_map.add_argument("root", nargs="?", default=".", help="Workspace root to scan")
    repo_map.add_argument("--profile", default="default", help="Profile from .context-bridge.toml")
    repo_map.add_argument("-o", "--output", help="Write map to this file instead of stdout")
    repo_map.add_argument("--format", choices=("markdown", "jsonl"), default="markdown")
    repo_map.add_argument("--include", action="append", help="Glob(s) to include; comma-separated is accepted")
    repo_map.add_argument("--exclude", action="append", help="Glob(s) to exclude; comma-separated is accepted")
    repo_map.add_argument("--ignore", action="append", help="Extra gitignore-style pattern(s)")
    repo_map.add_argument("--ext", action="append", help="Extension(s) to include")
    repo_map.add_argument("--include-dir", action="append", help="Directory prefix(es) to include")
    repo_map.add_argument("--query", default="", help="Task/query text used to rank symbols")
    repo_map.add_argument("--max-file-bytes", type=int, default=256 * 1024)
    repo_map.add_argument("--max-files", type=int, default=300)
    repo_map.add_argument("--max-symbols-per-file", type=int, default=24)
    repo_map.add_argument("--max-total-symbols", type=int, default=800)
    repo_map.add_argument("--no-gitignore", action="store_true", help="Do not read .gitignore/.contextbridgeignore")

    playbook = subparsers.add_parser("playbook", help="Create a staged context plan for a task")
    playbook.add_argument("root", nargs="?", default=".", help="Workspace root")
    playbook.add_argument("--task", required=True, help="Task or bug description")
    playbook.add_argument("-o", "--output", help="Write playbook to this file instead of stdout")
    playbook.add_argument("--max-files", type=int, default=16)
    playbook.add_argument("--max-total-bytes", type=int, default=1_000_000)
    playbook.add_argument("--no-tests", action="store_true")

    select = subparsers.add_parser("select", help="Select and bundle task-relevant context within a token budget")
    select.add_argument("root", nargs="?", default=".")
    select.add_argument("--task", required=True)
    select.add_argument("-o", "--output")
    select.add_argument("--include", action="append")
    select.add_argument("--exclude", action="append")
    select.add_argument("--ext", action="append")
    select.add_argument("--max-file-bytes", type=int, default=256 * 1024)
    select.add_argument("--max-files", type=int, default=24)
    select.add_argument("--max-tokens", type=int, default=30_000)
    select.add_argument("--token-model", default="gpt-5.5")
    select.add_argument("--json", action="store_true")
    select.add_argument("--no-tests", action="store_true")

    apply = subparsers.add_parser("apply", help="Apply SEARCH/REPLACE blocks")
    apply.add_argument("patch_file", help="Markdown file containing patch blocks")
    apply.add_argument("--root", default=".", help="Workspace root for patch paths")
    apply.add_argument("--write", action="store_true", help="Actually write files; default is dry-run")
    apply.add_argument("--no-backup", action="store_true", help="Disable backups when writing")
    apply.add_argument("--no-create", action="store_true", help="Disallow creating new files")
    apply.add_argument("--no-fuzzy", action="store_true", help="Disable line-normalized matching")
    apply.add_argument("--allow-non-unique", action="store_true", help="Use the first match if SEARCH is repeated")
    apply.add_argument("--max-file-bytes", type=int, default=2 * 1024 * 1024)
    apply.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    apply.add_argument("--no-diff", action="store_true", help="Hide unified diffs in text output")

    scan = subparsers.add_parser("scan", help="Scan selected files for secret-like content")
    scan.add_argument("root", nargs="?", default=".")
    scan.add_argument("--include", action="append")
    scan.add_argument("--exclude", action="append")
    scan.add_argument("--ext", action="append")
    scan.add_argument("--json", action="store_true")

    ask = subparsers.add_parser("ask", help="Send a prompt/context file to an OpenAI-compatible chat API")
    ask.add_argument("prompt_file", help="Prompt or context file")
    ask.add_argument("-o", "--output", help="Write model response to file")
    ask.add_argument("--base-url", help="OpenAI-compatible base URL; env CONTEXT_BRIDGE_BASE_URL also works")
    ask.add_argument("--api-key", help="API key; env CONTEXT_BRIDGE_API_KEY also works")
    ask.add_argument("--model", help="Model name; env CONTEXT_BRIDGE_MODEL also works")
    ask.add_argument("--system", default="Return concise, actionable output.")
    ask.add_argument("--temperature", type=float, default=0.2)

    mcp = subparsers.add_parser("mcp", help="Run the MCP server")
    mcp.add_argument("--transport", choices=("stdio", "sse", "streamable-http"), default="stdio")
    mcp.add_argument("--host", default="127.0.0.1")
    mcp.add_argument("--port", type=int, default=8000)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "bundle":
        return run_bundle(args)
    if args.command == "map":
        return run_map(args)
    if args.command == "apply":
        return run_apply(args)
    if args.command == "scan":
        return run_scan(args)
    if args.command == "ask":
        return run_ask(args)
    if args.command == "playbook":
        return run_playbook(args)
    if args.command == "select":
        return run_select(args)
    if args.command == "mcp":
        try:
            from .mcp_server import run
        except ImportError as exc:
            sys.stderr.write(f"MCP support is not installed: {exc}\n")
            sys.stderr.write('Install it with: python -m pip install "context-bridge[mcp]"\n')
            return 2

        run(transport=args.transport, host=args.host, port=args.port)
        return 0
    parser.error(f"unknown command: {args.command}")
    return 2


def run_bundle(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    profile = load_profile(root, args.profile).values
    options = BundleOptions(
        root=root,
        include_globs=choose_tuple(args.include, profile, "include", ("**/*",)),
        exclude_globs=choose_tuple(args.exclude, profile, "exclude", ()),
        extensions=tuple(item.lower() for item in choose_tuple(args.ext, profile, "extensions", ())),
        include_dirs=normalize_dir_filters(choose_tuple(args.include_dir, profile, "include_dirs", ())),
        exclude_dirs=choose_tuple(args.exclude_dir, profile, "exclude_dirs", BundleOptions(root=root).exclude_dirs),
        use_default_secret_excludes=not args.no_default_secret_excludes,
        max_file_bytes=choose_int(args.max_file_bytes, profile, "max_file_bytes", 512 * 1024),
        max_total_bytes=choose_int(args.max_total_bytes, profile, "max_total_bytes", 2 * 1024 * 1024),
        max_files=choose_int(args.max_files, profile, "max_files", 200),
        allow_hidden=args.allow_hidden or bool_value(profile.get("allow_hidden"), False),
        follow_symlinks=args.follow_symlinks or bool_value(profile.get("follow_symlinks"), False),
        respect_gitignore=not args.no_gitignore and bool_value(profile.get("respect_gitignore"), True),
        ignore_patterns=choose_tuple(args.ignore, profile, "ignore", ()),
        line_numbers=args.line_numbers or bool_value(profile.get("line_numbers"), False),
        manifest_only=args.manifest_only or bool_value(profile.get("manifest_only"), False),
        output_format=args.format if args.format != "markdown" else str_value(profile.get("format"), "markdown"),
        token_model=args.token_model,
        scan_secrets=not args.no_secret_scan,
        fail_on_secrets=args.fail_on_secrets,
    )
    policy = RootPolicy.single(root, allow_symlinks=args.follow_symlinks)
    result = create_bundle(options, policy=policy)
    if args.output:
        output = Path(args.output).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(result.text, encoding="utf-8")
        print(
            f"wrote {output} ({len(result.files)} files, {len(result.skipped)} skipped, "
            f"~{result.estimated_tokens} tokens)"
        )
    else:
        sys.stdout.write(result.text)
    return 0


def run_map(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    profile = load_profile(root, args.profile).values
    default_options = RepoMapOptions(root=root)
    options = RepoMapOptions(
        root=root,
        include_globs=choose_tuple(args.include, profile, "include", ("**/*",)),
        exclude_globs=choose_tuple(args.exclude, profile, "exclude", ()),
        extensions=tuple(item.lower() for item in choose_tuple(args.ext, profile, "extensions", default_options.extensions)),
        include_dirs=normalize_dir_filters(choose_tuple(args.include_dir, profile, "include_dirs", ())),
        query=args.query or str_value(profile.get("query"), ""),
        max_file_bytes=choose_int(args.max_file_bytes, profile, "map_max_file_bytes", 256 * 1024),
        max_files=choose_int(args.max_files, profile, "map_max_files", 300),
        max_symbols_per_file=choose_int(args.max_symbols_per_file, profile, "max_symbols_per_file", 24),
        max_total_symbols=choose_int(args.max_total_symbols, profile, "max_total_symbols", 800),
        respect_gitignore=not args.no_gitignore and bool_value(profile.get("respect_gitignore"), True),
        ignore_patterns=choose_tuple(args.ignore, profile, "ignore", ()),
        output_format=args.format if args.format != "markdown" else str_value(profile.get("map_format"), "markdown"),
    )
    result = create_repo_map(options, policy=RootPolicy.single(root))
    if args.output:
        output = Path(args.output).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(result.text, encoding="utf-8")
        print(f"wrote {output} ({len(result.symbols)} symbols, {len(result.skipped)} skipped)")
    else:
        sys.stdout.write(result.text)
    return 0


def run_apply(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    patch_file = Path(args.patch_file).expanduser()
    patch_text = patch_file.read_text(encoding="utf-8-sig")
    result = apply_patch_text(
        patch_text,
        PatchOptions(
            root=root,
            dry_run=not args.write,
            backup=not args.no_backup,
            create=not args.no_create,
            fuzzy=not args.no_fuzzy,
            require_unique=not args.allow_non_unique,
            max_file_bytes=args.max_file_bytes,
            output_format="json" if args.json else "text",
        ),
        policy=RootPolicy.single(root),
    )
    sys.stdout.write(
        format_apply_result(
            result,
            output_format="json" if args.json else "text",
            include_diffs=not args.no_diff,
        )
    )
    return 0 if result.ok else 1


def run_scan(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    result = create_bundle(
        BundleOptions(
            root=root,
            include_globs=parse_csv(args.include) or ("**/*",),
            exclude_globs=parse_csv(args.exclude),
            extensions=tuple(item.lower() for item in parse_csv(args.ext)),
            manifest_only=True,
            scan_secrets=True,
        ),
        policy=RootPolicy.single(root),
    )
    findings = result.secret_findings
    if args.json:
        import json

        sys.stdout.write(json.dumps([item.__dict__ for item in findings], ensure_ascii=False, indent=2) + "\n")
    else:
        if not findings:
            sys.stdout.write("No secret-like content found.\n")
        for item in findings:
            sys.stdout.write(f"{item.path}:{item.line} {item.kind} {item.preview}\n")
    return 1 if findings else 0


def run_ask(args: argparse.Namespace) -> int:
    prompt_path = Path(args.prompt_file).expanduser()
    prompt = prompt_path.read_text(encoding="utf-8-sig")
    sys.stderr.write(f"prompt tokens: {count_tokens(prompt, args.model or 'gpt-5.5')}\n")
    response = chat_text(
        prompt,
        options_from_env(
            base_url=args.base_url,
            api_key=args.api_key,
            model=args.model,
            system=args.system,
            temperature=args.temperature,
        ),
    )
    if args.output:
        output = Path(args.output).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(response, encoding="utf-8")
        print(f"wrote {output}")
    else:
        sys.stdout.write(response)
        if not response.endswith("\n"):
            sys.stdout.write("\n")
    return 0


def run_playbook(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    result = create_playbook(
        PlaybookOptions(
            root=root,
            task=args.task,
            max_files=args.max_files,
            max_total_bytes=args.max_total_bytes,
            include_tests=not args.no_tests,
        ),
        policy=RootPolicy.single(root),
    )
    if args.output:
        output = Path(args.output).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(result.text, encoding="utf-8")
        print(f"wrote {output} ({len(result.candidate_files)} candidate files)")
    else:
        sys.stdout.write(result.text)
    return 0


def run_select(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    result = select_context(
        SelectOptions(
            root=root,
            task=args.task,
            include_globs=parse_csv(args.include) or ("**/*",),
            exclude_globs=parse_csv(args.exclude),
            extensions=tuple(item.lower() for item in parse_csv(args.ext)),
            max_file_bytes=args.max_file_bytes,
            max_files=args.max_files,
            max_tokens=args.max_tokens,
            token_model=args.token_model,
            include_tests=not args.no_tests,
            output_format="json" if args.json else "markdown",
        ),
        policy=RootPolicy.single(root),
    )
    if args.output:
        output = Path(args.output).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(result.text, encoding="utf-8")
        print(f"wrote {output} ({len(result.selected)} selected files)")
    else:
        sys.stdout.write(result.text)
    return 0 if result.selected else 1


def normalize_dir_filters(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(value.strip("/\\").replace("\\", "/") for value in values if value.strip("/\\"))


def choose_tuple(cli_values: list[str] | None, profile: dict[str, object], key: str, default: tuple[str, ...]) -> tuple[str, ...]:
    parsed = parse_csv(cli_values)
    if parsed:
        return parsed
    profiled = list_value(profile.get(key))
    return profiled or default


def choose_int(cli_value: int, profile: dict[str, object], key: str, default: int) -> int:
    if cli_value != default:
        return cli_value
    return int_value(profile.get(key), default)


if __name__ == "__main__":
    raise SystemExit(main())
