"""Generate staged context plans for web LLMs and subagents."""

from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import Path

from .repomap import RepoMapOptions, create_repo_map
from .safety import RootPolicy


COMMON_CONTEXT_FILES = (
    "README.md",
    "AGENTS.md",
    "package.json",
    "pnpm-lock.yaml",
    "pyproject.toml",
    "requirements.txt",
    "Cargo.toml",
    "go.mod",
    "tsconfig.json",
    "vite.config.ts",
)


@dataclass(frozen=True)
class PlaybookOptions:
    root: Path
    task: str
    max_files: int = 16
    max_total_bytes: int = 1_000_000
    include_tests: bool = True
    output_format: str = "markdown"


@dataclass(frozen=True)
class PlaybookResult:
    root: Path
    candidate_files: tuple[str, ...]
    text: str


def create_playbook(options: PlaybookOptions, policy: RootPolicy | None = None) -> PlaybookResult:
    policy = policy or RootPolicy.single(options.root)
    root = policy.resolve_root(options.root)
    repo_map = create_repo_map(
        RepoMapOptions(
            root=root,
            query=options.task,
            max_total_symbols=200,
            max_symbols_per_file=8,
        ),
        policy=policy,
    )
    candidates = choose_candidate_files(root, repo_map.symbols, options)
    text = render_playbook(root, options, candidates)
    return PlaybookResult(root=root, candidate_files=tuple(candidates), text=text)


def choose_candidate_files(root: Path, symbols: tuple[object, ...], options: PlaybookOptions) -> list[str]:
    seen: set[str] = set()
    candidates: list[str] = []

    for name in COMMON_CONTEXT_FILES:
        if (root / name).is_file():
            candidates.append(name)
            seen.add(name)

    for symbol in symbols:
        path = getattr(symbol, "path")
        if path not in seen:
            candidates.append(path)
            seen.add(path)
        if len(candidates) >= options.max_files:
            break

    if options.include_tests:
        for path in list(candidates):
            test_candidates = related_tests(root, path)
            for test_path in test_candidates:
                if test_path not in seen and len(candidates) < options.max_files:
                    candidates.append(test_path)
                    seen.add(test_path)

    return candidates[: options.max_files]


def related_tests(root: Path, source_path: str) -> list[str]:
    path = Path(source_path)
    stem = path.stem
    candidates = [
        Path("tests") / path,
        Path("tests") / f"test_{stem}.py",
        path.with_name(f"{stem}.test{path.suffix}"),
        path.with_name(f"{stem}.spec{path.suffix}"),
    ]
    found: list[str] = []
    for candidate in candidates:
        full = root / candidate
        if full.is_file():
            found.append(candidate.as_posix())
    return found


def render_playbook(root: Path, options: PlaybookOptions, candidates: list[str]) -> str:
    include_arg = ",".join(candidates) if candidates else "**/*"
    root_arg = quote(str(root))
    task = options.task.strip() or "<describe the task>"
    bundle_command = (
        f"context-bridge bundle {root_arg} "
        f"--include {quote(include_arg)} --max-total-bytes {options.max_total_bytes} -o context.md"
    )
    map_command = (
        f"context-bridge map {root_arg} "
        f"--query {quote(task)} -o repo-map.md"
    )

    lines = [
        "# Context Playbook",
        "",
        f"- Root: `{root}`",
        f"- Task: `{task}`",
        f"- Candidate files: `{len(candidates)}`",
        "",
        "## Stage 1: Scope",
        "",
        "Run a repository map before sending full file contents:",
        "",
        "```bash",
        map_command,
        "```",
        "",
        "## Stage 2: Pack",
        "",
        "Start with these candidate files. Widen only if the model can name what is missing:",
        "",
    ]
    if candidates:
        lines.extend(f"- `{path}`" for path in candidates)
    else:
        lines.append("- No symbols found; start with manifest-only mode.")
    lines.extend(
        [
            "",
            "```bash",
            bundle_command,
            "```",
            "",
            "## Stage 3: Prompt The Model",
            "",
            "Use this prompt with the generated context:",
            "",
            "```text",
            f"Task: {task}",
            "",
            "Use the provided repository context only. If required files are missing, list the exact paths or globs to fetch next.",
            "When proposing code changes, return only SemPatch YAML blocks.",
            "Every selector.rule must match exactly one AST node. Add selector.anchor when needed.",
            "Do not base edits on line numbers or raw string replacement.",
            "For new files, use op: create_file with content.",
            "",
            "--- sempatch ---",
            "file: src/example.py",
            "language: python",
            "op: replace",
            "selector:",
            "  rule:",
            "    pattern: |",
            "      def target():",
            "        $$$BODY",
            "replacement: |",
            "  def target():",
            "      return 'updated'",
            "--- end sempatch ---",
            "```",
            "",
            "## Stage 4: Apply",
            "",
            "Dry-run first, then write:",
            "",
            "```bash",
            f"context-bridge apply answer.md --root {root_arg}",
            f"context-bridge apply answer.md --root {root_arg} --write",
            "```",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def quote(value: str) -> str:
    if "\\" in value:
        return '"' + value.replace('"', '\\"') + '"'
    return shlex.quote(value)
