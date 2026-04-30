"""Command line interface for Context Bridge."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .bundle import BundleOptions, create_bundle
from .config import bool_value, int_value, list_value, load_profile, str_value
from .patches import PatchOptions, apply_patch_text, format_apply_result
from .playbook import PlaybookOptions, create_playbook
from .repomap import RepoMapOptions, create_repo_map
from .safety import RootPolicy, parse_csv
from .select import SelectOptions, select_context
from .secrets import scan_text
from .migrate import migrate_legacy_patch_text
from .txn import Transaction, gc_transactions, list_transactions, recover_incomplete_transactions
from .verify import run_verify_command


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="context-bridge",
        description="Pack semantic repository context and apply transactional SemPatch edits.",
    )
    parser.add_argument("--version", action="version", version=f"context-bridge {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    bundle = subparsers.add_parser("bundle", help="Create a bounded context bundle")
    bundle.add_argument("root", nargs="?", default=".", help="Workspace root to scan")
    bundle.add_argument("--profile", default="default", help="Profile from .context-bridge.toml")
    bundle.add_argument("-o", "--output", help="Write bundle to this file instead of stdout")
    bundle.add_argument("--format", choices=("markdown", "xml", "jsonl"), default="markdown")
    bundle.add_argument("--include", action="append")
    bundle.add_argument("--exclude", action="append")
    bundle.add_argument("--ignore", action="append")
    bundle.add_argument("--ext", action="append")
    bundle.add_argument("--include-dir", action="append")
    bundle.add_argument("--exclude-dir", action="append")
    bundle.add_argument("--max-file-bytes", type=int, default=512 * 1024)
    bundle.add_argument("--max-total-bytes", type=int, default=2 * 1024 * 1024)
    bundle.add_argument("--max-files", type=int, default=200)
    bundle.add_argument("--allow-hidden", action="store_true")
    bundle.add_argument("--follow-symlinks", action="store_true")
    bundle.add_argument("--no-gitignore", action="store_true")
    bundle.add_argument("--line-numbers", action="store_true")
    bundle.add_argument("--manifest-only", action="store_true")
    bundle.add_argument("--no-default-secret-excludes", action="store_true")
    bundle.add_argument("--token-model", default="gpt-5.5")
    bundle.add_argument("--no-secret-scan", action="store_true")
    bundle.add_argument("--fail-on-secrets", action="store_true")
    bundle.add_argument("--visual", action="store_true", help="Append component screenshot/ARIA snapshots when available")

    repo_map = subparsers.add_parser("map", help="Create a repository symbol/reference map")
    repo_map.add_argument("root", nargs="?", default=".")
    repo_map.add_argument("--profile", default="default")
    repo_map.add_argument("-o", "--output")
    repo_map.add_argument("--format", choices=("markdown", "jsonl"), default="markdown")
    repo_map.add_argument("--include", action="append")
    repo_map.add_argument("--exclude", action="append")
    repo_map.add_argument("--ignore", action="append")
    repo_map.add_argument("--ext", action="append")
    repo_map.add_argument("--include-dir", action="append")
    repo_map.add_argument("--query", default="")
    repo_map.add_argument("--max-file-bytes", type=int, default=256 * 1024)
    repo_map.add_argument("--max-files", type=int, default=300)
    repo_map.add_argument("--max-symbols-per-file", type=int, default=24)
    repo_map.add_argument("--max-total-symbols", type=int, default=800)
    repo_map.add_argument("--no-gitignore", action="store_true")

    playbook = subparsers.add_parser("playbook", help="Create a staged context plan for a task")
    playbook.add_argument("root", nargs="?", default=".")
    playbook.add_argument("--task", required=True)
    playbook.add_argument("-o", "--output")
    playbook.add_argument("--max-files", type=int, default=16)
    playbook.add_argument("--max-total-bytes", type=int, default=1_000_000)
    playbook.add_argument("--no-tests", action="store_true")

    select = subparsers.add_parser("select", help="Select and bundle task-relevant context")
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

    apply = subparsers.add_parser("apply", help="Apply SemPatch YAML blocks transactionally")
    apply.add_argument("patch_file", help="Markdown/YAML file containing SemPatch blocks")
    apply.add_argument("--root", default=".", help="Workspace root for patch paths")
    apply.add_argument("--write", action="store_true", help="Actually write files; default is dry-run")
    apply.add_argument("--no-create", action="store_true", help="Disallow creating new files")
    apply.add_argument("--no-verify", action="store_true", help="Skip configured verification hooks")
    apply.add_argument("--max-file-bytes", type=int, default=2 * 1024 * 1024)
    apply.add_argument("--json", action="store_true")
    apply.add_argument("--no-diff", action="store_true")

    migrate = subparsers.add_parser("migrate-old-patches", help="Convert one legacy patch file to SemPatch")
    migrate.add_argument("patch_file")
    migrate.add_argument("-o", "--output")

    scan = subparsers.add_parser("scan", help="Scan selected files for secret-like content")
    scan.add_argument("root", nargs="?", default=".")
    scan.add_argument("--include", action="append")
    scan.add_argument("--exclude", action="append")
    scan.add_argument("--ext", action="append")
    scan.add_argument("--json", action="store_true")

    verify = subparsers.add_parser("verify", help="Run configured .context-bridge.toml verification hooks")
    verify.add_argument("root", nargs="?", default=".")
    verify.add_argument("--no-run", action="store_true")

    txn = subparsers.add_parser("txn", help="Inspect and recover Context Bridge transactions")
    txn_sub = txn.add_subparsers(dest="txn_command", required=True)
    txn_list = txn_sub.add_parser("list")
    txn_list.add_argument("--root", default=".")
    txn_rb = txn_sub.add_parser("rollback")
    txn_rb.add_argument("id")
    txn_rb.add_argument("--root", default=".")
    txn_gc = txn_sub.add_parser("gc")
    txn_gc.add_argument("--root", default=".")
    txn_gc.add_argument("--older-than-days", type=int, default=14)
    txn_rec = txn_sub.add_parser("recover")
    txn_rec.add_argument("--root", default=".")

    ext = subparsers.add_parser("ext", help="Run or pair the browser companion bridge")
    ext.add_argument("ext_args", nargs=argparse.REMAINDER)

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
    if args.command == "migrate-old-patches":
        return run_migrate(args)
    if args.command == "verify":
        return run_verify(args)
    if args.command == "txn":
        return run_txn(args)
    if args.command == "ext":
        from .ext_bridge import main as ext_main

        return ext_main(args.ext_args)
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
        visual=args.visual or bool_value(profile.get("visual"), False),
    )
    result = create_bundle(options, policy=RootPolicy.single(root, allow_symlinks=args.follow_symlinks))
    return write_or_stdout(args.output, result.text, f"{len(result.files)} files, {len(result.skipped)} skipped")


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
    return write_or_stdout(args.output, result.text, f"{len(result.symbols)} symbols, {len(result.skipped)} skipped")


def run_apply(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    patch_text = Path(args.patch_file).expanduser().read_text(encoding="utf-8-sig")
    result = apply_patch_text(
        patch_text,
        PatchOptions(
            root=root,
            dry_run=not args.write,
            create=not args.no_create,
            max_file_bytes=args.max_file_bytes,
            output_format="json" if args.json else "text",
            verify=not args.no_verify,
        ),
        policy=RootPolicy.single(root),
    )
    sys.stdout.write(format_apply_result(result, output_format="json" if args.json else "text", include_diffs=not args.no_diff))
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


def run_migrate(args: argparse.Namespace) -> int:
    source = Path(args.patch_file).expanduser()
    text = source.read_text(encoding="utf-8-sig")
    migrated = migrate_legacy_patch_text(text)
    return write_or_stdout(args.output, migrated, "legacy patch migrated to SemPatch")


def run_verify(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    result = run_verify_command(root, enabled=not args.no_run)
    if result.ok:
        print("verify: ok")
        return 0
    for error in result.errors:
        print(f"{error.language}: {' '.join(error.command)} exited {error.returncode}")
        print(error.output.rstrip())
    return 1


def run_txn(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    if args.txn_command == "list":
        for record in list_transactions(root):
            print(f"{record.transaction_id}\t{record.state}\t{', '.join(record.files)}")
        return 0
    if args.txn_command == "rollback":
        txn = Transaction(root, RootPolicy.single(root), transaction_id=args.id)
        txn.rollback()
        print(f"rolled back {args.id}")
        return 0
    if args.txn_command == "gc":
        removed = gc_transactions(root, older_than_days=args.older_than_days)
        print(f"removed {removed} transactions")
        return 0
    if args.txn_command == "recover":
        recovered = recover_incomplete_transactions(root)
        print(f"recovered {len(recovered)} transactions")
        return 0
    return 2


def run_playbook(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser().resolve()
    result = create_playbook(
        PlaybookOptions(root=root, task=args.task, max_files=args.max_files, max_total_bytes=args.max_total_bytes, include_tests=not args.no_tests),
        policy=RootPolicy.single(root),
    )
    return write_or_stdout(args.output, result.text, f"{len(result.candidate_files)} candidate files")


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
    rc = write_or_stdout(args.output, result.text, f"{len(result.selected)} selected files")
    return rc if result.selected else 1


def write_or_stdout(output: str | None, text: str, summary: str) -> int:
    if output:
        output_path = Path(output).expanduser()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(text, encoding="utf-8")
        print(f"wrote {output_path} ({summary})")
    else:
        sys.stdout.write(text)
    return 0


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
