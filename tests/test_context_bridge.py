from __future__ import annotations

import tempfile
import unittest
import json
import os
from unittest import mock
from pathlib import Path

from context_bridge.bundle import BundleOptions, create_bundle
from context_bridge.cli import main as cli_main
from context_bridge.norm import NormalizedView
from context_bridge.patches import PatchOptions, apply_patch_text
from context_bridge.playbook import PlaybookOptions, create_playbook
from context_bridge.migrate import migrate_legacy_patch_text
from context_bridge.repomap import RepoMapOptions, create_repo_map
from context_bridge.safety import RootPolicy
from context_bridge.select import SelectOptions, select_context
from context_bridge.ext_bridge import NATIVE_HOST_NAME, write_native_manifest


class ContextBridgeTests(unittest.TestCase):
    def test_bundle_excludes_secrets_and_respects_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
            (root / ".env").write_text("TOKEN=secret\n", encoding="utf-8")
            (root / "node_modules").mkdir()
            (root / "node_modules" / "pkg.js").write_text("ignored\n", encoding="utf-8")

            result = create_bundle(BundleOptions(root=root, include_globs=("**/*",), max_total_bytes=10000), policy=RootPolicy.single(root))

            self.assertIn("src/app.py", result.text)
            self.assertNotIn("TOKEN=secret", result.text)
            self.assertNotIn("node_modules/pkg.js", result.text)
            self.assertIsInstance(result.estimated_tokens, int)

    def test_bundle_respects_gitignore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".gitignore").write_text("ignored.py\nbuild/\n", encoding="utf-8")
            (root / "kept.py").write_text("print('kept')\n", encoding="utf-8")
            (root / "ignored.py").write_text("print('ignored')\n", encoding="utf-8")
            (root / "build").mkdir()
            (root / "build" / "out.py").write_text("print('build')\n", encoding="utf-8")

            result = create_bundle(BundleOptions(root=root, include_globs=("**/*",)), policy=RootPolicy.single(root))

            self.assertIn("kept.py", result.text)
            self.assertNotIn("ignored.py", result.text)
            self.assertNotIn("build/out.py", result.text)

    def test_cli_profile_controls_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "context.md"
            (root / ".context-bridge.toml").write_text(
                "[profiles.default]\ninclude = ['src/**/*.py']\nmax_total_bytes = 10000\n",
                encoding="utf-8",
            )
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("print('src')\n", encoding="utf-8")
            (root / "other.py").write_text("print('other')\n", encoding="utf-8")

            rc = cli_main(["bundle", str(root), "-o", str(out)])

            self.assertEqual(0, rc)
            text = out.read_text(encoding="utf-8")
            self.assertIn("src/app.py", text)
            self.assertNotIn("other.py", text)

    def test_repo_map_extracts_and_ranks_symbols(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "auth.py").write_text(
                "class AuthService:\n"
                "    def login(self):\n"
                "        pass\n\n"
                "def unrelated():\n"
                "    pass\n",
                encoding="utf-8",
            )

            result = create_repo_map(RepoMapOptions(root=root, query="login auth"), policy=RootPolicy.single(root))

            self.assertIn("AuthService", result.text)
            self.assertIn("login", result.text)
            self.assertIn("pagerank", result.text)
            self.assertGreaterEqual(result.symbols[0].score, result.symbols[-1].score)

    def test_playbook_asks_for_sempatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# Demo\n", encoding="utf-8")
            (root / "auth.py").write_text("class AuthService:\n    def login(self):\n        pass\n", encoding="utf-8")

            result = create_playbook(PlaybookOptions(root=root, task="fix auth login", max_files=4), policy=RootPolicy.single(root))

            self.assertIn("README.md", result.candidate_files)
            self.assertIn("auth.py", result.candidate_files)
            self.assertIn("SemPatch", result.text)
            self.assertNotIn("legacy patch", result.text)

    def test_select_context_prefers_task_relevant_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "auth.py").write_text(
                "class AuthService:\n"
                "    def login(self):\n"
                "        return 'token'\n",
                encoding="utf-8",
            )
            (root / "billing.py").write_text("def invoice():\n    return 1\n", encoding="utf-8")

            result = select_context(SelectOptions(root=root, task="fix auth login token", max_files=1), policy=RootPolicy.single(root))

            self.assertEqual(("auth.py",), tuple(item.path for item in result.selected))
            self.assertIn("Selection Rationale", result.text)
            self.assertIn("pagerank", result.text)

    def test_normalized_view_projects_nfc_match(self) -> None:
        original = "label = 'Cafe\u0301'\n"
        view = NormalizedView.from_text(original)
        start = view.normalized.index("Café")
        end = start + len("Café")
        orig_start, orig_end = view.project_span(start, end)
        self.assertEqual("Cafe\u0301", original[orig_start:orig_end])

    def test_apply_sempatch_dry_run_does_not_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "app.py"
            target.write_text("def hello():\n    return 'old'\n", encoding="utf-8")
            patch = """--- sempatch ---
file: app.py
language: python
op: replace
selector:
  rule:
    pattern: |
      def hello():
        $$$BODY
replacement: |
  def hello():
      return 'new'
--- end sempatch ---
"""

            result = apply_patch_text(patch, PatchOptions(root=root, dry_run=True), policy=RootPolicy.single(root))

            self.assertTrue(result.ok)
            self.assertEqual("def hello():\n    return 'old'\n", target.read_text(encoding="utf-8"))
            self.assertIn("return 'new'", result.outcomes[0].diff)
            self.assertEqual("ast-grep:rule", result.outcomes[0].strategy)

    def test_apply_sempatch_rejects_path_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            patch = """--- sempatch ---
file: ../outside.py
language: python
op: create_file
content: |
  print("bad")
--- end sempatch ---
"""

            result = apply_patch_text(patch, PatchOptions(root=root, dry_run=False), policy=RootPolicy.single(root))

            self.assertFalse(result.ok)
            self.assertEqual("unsafe-path", result.outcomes[0].status)

    def test_apply_sempatch_rejects_ambiguous_selector(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "app.py"
            target.write_text("def same():\n    return 1\n\ndef same():\n    return 2\n", encoding="utf-8")
            patch = """--- sempatch ---
file: app.py
language: python
op: replace
selector:
  rule:
    pattern: |
      def same():
        $$$BODY
replacement: |
  def same():
      return 3
--- end sempatch ---
"""

            result = apply_patch_text(patch, PatchOptions(root=root, dry_run=True), policy=RootPolicy.single(root))

            self.assertFalse(result.ok)
            self.assertEqual("match-failed", result.outcomes[0].status)
            self.assertIn("matched 2 nodes", result.outcomes[0].message)

    def test_apply_sempatch_is_all_or_nothing_across_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text("def a():\n    return 1\n", encoding="utf-8")
            (root / "b.py").write_text("def b():\n    return 2\n", encoding="utf-8")
            patch = """--- sempatch ---
file: a.py
language: python
op: replace
selector:
  rule:
    pattern: |
      def a():
        $$$BODY
replacement: |
  def a():
      return 10
--- end sempatch ---
--- sempatch ---
file: b.py
language: python
op: replace
selector:
  rule:
    pattern: |
      def missing():
        $$$BODY
replacement: |
  def missing():
      return 20
--- end sempatch ---
"""

            result = apply_patch_text(patch, PatchOptions(root=root, dry_run=False), policy=RootPolicy.single(root))

            self.assertFalse(result.ok)
            self.assertEqual("not-written", result.outcomes[0].status)
            self.assertEqual("match-failed", result.outcomes[1].status)
            self.assertEqual("def a():\n    return 1\n", (root / "a.py").read_text(encoding="utf-8"))
            self.assertEqual("def b():\n    return 2\n", (root / "b.py").read_text(encoding="utf-8"))

    def test_create_file_is_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            patch = """--- sempatch ---
file: created.py
language: python
op: create_file
content: |
  print("created")
--- end sempatch ---
"""

            result = apply_patch_text(patch, PatchOptions(root=root, dry_run=False, verify=False), policy=RootPolicy.single(root))

            self.assertTrue(result.ok)
            self.assertEqual('print("created")\n', (root / "created.py").read_text(encoding="utf-8"))

    def test_migrate_legacy_patch_to_sempatch(self) -> None:
        old_start = "<" * 7 + " SEARCH"
        old_end = ">" * 7 + " REPLACE"
        old_header = "--- " + "文件路径：app.py" + " ---"
        legacy = (
            f"{old_header}\n"
            f"{old_start}\n"
            "def hello():\n"
            "    return 'old'\n"
            "=======\n"
            "def hello():\n"
            "    return 'new'\n"
            f"{old_end}\n"
        )

        migrated = migrate_legacy_patch_text(legacy)

        self.assertIn("--- sempatch ---", migrated)
        self.assertIn("file: app.py", migrated)
        self.assertIn("op: replace", migrated)
        self.assertIn("selector:", migrated)
        self.assertIn("replacement: |", migrated)

    def test_cli_no_longer_has_ask(self) -> None:
        with self.assertRaises(SystemExit) as raised:
            cli_main(["unknown-command"])
        self.assertNotEqual(0, raised.exception.code)

    def test_native_manifest_generation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / "native-host.json"
            host = root / "context-bridge-native-host"

            written = write_native_manifest("abc123", output, host_path=host)

            data = json.loads(written.read_text(encoding="utf-8"))
            self.assertEqual(NATIVE_HOST_NAME, data["name"])
            self.assertEqual(str(host), data["path"])
            self.assertEqual(["chrome-extension://abc123/"], data["allowed_origins"])

    def test_transaction_commit_failure_rolls_back_written_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text("def a():\n    return 1\n", encoding="utf-8")
            (root / "b.py").write_text("def b():\n    return 2\n", encoding="utf-8")
            patch = """--- sempatch ---
file: a.py
language: python
op: replace
selector:
  rule:
    pattern: |
      def a():
        $$$BODY
replacement: |
  def a():
      return 10
--- end sempatch ---
--- sempatch ---
file: b.py
language: python
op: replace
selector:
  rule:
    pattern: |
      def b():
        $$$BODY
replacement: |
  def b():
      return 20
--- end sempatch ---
"""
            real_replace = os.replace

            def flaky_replace(src: str | Path, dst: str | Path) -> None:
                if str(dst).endswith("b.py"):
                    raise OSError("simulated disk failure")
                real_replace(src, dst)

            with mock.patch("context_bridge.txn.os.replace", side_effect=flaky_replace):
                result = apply_patch_text(patch, PatchOptions(root=root, dry_run=False, verify=False), policy=RootPolicy.single(root))

            self.assertFalse(result.ok)
            self.assertEqual("transaction-failed", result.outcomes[0].status)
            self.assertIn("rolled back", result.outcomes[0].message)
            self.assertEqual("def a():\n    return 1\n", (root / "a.py").read_text(encoding="utf-8"))
            self.assertEqual("def b():\n    return 2\n", (root / "b.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
