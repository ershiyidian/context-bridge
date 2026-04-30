from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from context_bridge.bundle import BundleOptions, create_bundle
from context_bridge.cli import main as cli_main
from context_bridge.patches import PatchOptions, apply_patch_text
from context_bridge.playbook import PlaybookOptions, create_playbook
from context_bridge.repomap import RepoMapOptions, create_repo_map
from context_bridge.safety import RootPolicy
from context_bridge.select import SelectOptions, select_context


class ContextBridgeTests(unittest.TestCase):
    def test_bundle_excludes_secrets_and_respects_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
            (root / ".env").write_text("TOKEN=secret\n", encoding="utf-8")
            (root / "node_modules").mkdir()
            (root / "node_modules" / "pkg.js").write_text("ignored\n", encoding="utf-8")

            result = create_bundle(
                BundleOptions(root=root, include_globs=("**/*",), max_total_bytes=10000),
                policy=RootPolicy.single(root),
            )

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

            result = create_bundle(
                BundleOptions(root=root, include_globs=("**/*",)),
                policy=RootPolicy.single(root),
            )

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

    def test_secret_scan_reports_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            secret_value = "very-secret-test-" + "value-123456"
            key_name = "API" + "_KEY"
            (root / "config.py").write_text(f"{key_name}='{secret_value}'\n", encoding="utf-8")

            result = create_bundle(
                BundleOptions(root=root, include_globs=("**/*",), fail_on_secrets=True),
                policy=RootPolicy.single(root),
            )

            self.assertEqual(1, len(result.secret_findings))
            self.assertNotIn("abcdefghijklmnopqrstuvwxyz", result.text)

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

            result = create_repo_map(
                RepoMapOptions(root=root, query="login auth"),
                policy=RootPolicy.single(root),
            )

            self.assertIn("AuthService", result.text)
            self.assertIn("login", result.text)
            self.assertGreaterEqual(result.symbols[0].score, result.symbols[-1].score)

    def test_playbook_selects_candidate_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# Demo\n", encoding="utf-8")
            (root / "auth.py").write_text("class AuthService:\n    def login(self):\n        pass\n", encoding="utf-8")

            result = create_playbook(
                PlaybookOptions(root=root, task="fix auth login", max_files=4),
                policy=RootPolicy.single(root),
            )

            self.assertIn("README.md", result.candidate_files)
            self.assertIn("auth.py", result.candidate_files)
            self.assertIn("SEARCH/REPLACE", result.text)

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

            result = select_context(
                SelectOptions(root=root, task="fix auth login token", max_files=1),
                policy=RootPolicy.single(root),
            )

            self.assertEqual(("auth.py",), tuple(item.path for item in result.selected))
            self.assertIn("Selection Rationale", result.text)
            self.assertIn("auth.py", result.text)

    def test_apply_patch_dry_run_does_not_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "app.py"
            target.write_text("def hello():\n    return 'old'\n", encoding="utf-8")
            patch = """--- 文件路径：app.py ---
<<<<<<< SEARCH
def hello():
    return 'old'
=======
def hello():
    return 'new'
>>>>>>> REPLACE
"""

            result = apply_patch_text(
                patch,
                PatchOptions(root=root, dry_run=True),
                policy=RootPolicy.single(root),
            )

            self.assertTrue(result.ok)
            self.assertEqual("def hello():\n    return 'old'\n", target.read_text(encoding="utf-8"))
            self.assertIn("return 'new'", result.outcomes[0].diff)

    def test_apply_patch_rejects_path_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            patch = """--- 文件路径：../outside.py ---
<<<<<<< SEARCH
=======
print("bad")
>>>>>>> REPLACE
"""

            result = apply_patch_text(
                patch,
                PatchOptions(root=root, dry_run=False),
                policy=RootPolicy.single(root),
            )

            self.assertFalse(result.ok)
            self.assertEqual("unsafe-path", result.outcomes[0].status)

    def test_apply_patch_rejects_ambiguous_search(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "app.py"
            target.write_text("x = 1\nx = 1\n", encoding="utf-8")
            patch = """--- 文件路径：app.py ---
<<<<<<< SEARCH
x = 1
=======
x = 2
>>>>>>> REPLACE
"""

            result = apply_patch_text(
                patch,
                PatchOptions(root=root, dry_run=True),
                policy=RootPolicy.single(root),
            )

            self.assertFalse(result.ok)
            self.assertEqual("match-failed", result.outcomes[0].status)
            self.assertIn("matched 2 times", result.outcomes[0].message)

    def test_apply_patch_is_all_or_nothing_per_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "app.py"
            target.write_text("a = 1\nb = 2\n", encoding="utf-8")
            patch = """--- 文件路径：app.py ---
<<<<<<< SEARCH
a = 1
=======
a = 10
>>>>>>> REPLACE
<<<<<<< SEARCH
missing = 3
=======
missing = 4
>>>>>>> REPLACE
"""

            result = apply_patch_text(
                patch,
                PatchOptions(root=root, dry_run=False),
                policy=RootPolicy.single(root),
            )

            self.assertFalse(result.ok)
            self.assertEqual("not-written", result.outcomes[0].status)
            self.assertEqual("match-failed", result.outcomes[1].status)
            self.assertEqual("a = 1\nb = 2\n", target.read_text(encoding="utf-8"))

    def test_apply_simple_unified_diff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "app.py"
            target.write_text("def hello():\n    return 'old'\n", encoding="utf-8")
            patch = """--- a/app.py
+++ b/app.py
@@
 def hello():
-    return 'old'
+    return 'new'
"""

            result = apply_patch_text(
                patch,
                PatchOptions(root=root, dry_run=True),
                policy=RootPolicy.single(root),
            )

            self.assertTrue(result.ok)
            self.assertIn("return 'new'", result.outcomes[0].diff)

    def test_fenced_file_block_creates_new_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            patch = """```python file=created.py
print("created")
```"""

            result = apply_patch_text(
                patch,
                PatchOptions(root=root, dry_run=False),
                policy=RootPolicy.single(root),
            )

            self.assertTrue(result.ok)
            self.assertEqual('print("created")\n', (root / "created.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
