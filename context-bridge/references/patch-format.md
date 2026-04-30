# Patch Format Details

## Canonical Format

```text
--- 文件路径：relative/path.ext ---
<<<<<<< SEARCH
exact old text
=======
replacement text
>>>>>>> REPLACE
```

Rules:

- Paths are relative to `--root`.
- Absolute paths are accepted only if they remain inside the allowed root.
- Existing-file edits require non-empty `SEARCH`.
- New files require empty `SEARCH`.
- Each `SEARCH` must match exactly once by default.
- Matching tries exact text, then trimmed outer newlines, then trailing-whitespace-tolerant line matching.

## Failure Fixes

If matching fails:

- Regenerate the bundle from the current files.
- Include more unchanged context around the edit.
- Check whether a formatter changed whitespace.
- Avoid copying line-number prefixes into patches.

If matching is ambiguous:

- Expand `SEARCH` upward and downward until it is unique.
- Do not set `--allow-non-unique` unless the file is disposable or the repeated block is intentionally identical.

## Safety Model

The tool rejects path traversal and root escapes. Writes are atomic. Existing files are backed up under `.context-bridge/backups` by default. Patch application is all-or-nothing per file: if any patch for a file fails, that file is not written.

## Additional Accepted Inputs

Unified diff hunks are accepted when they include enough unchanged context to map to a unique SEARCH block:

```diff
--- a/src/example.py
+++ b/src/example.py
@@
-old code
+new code
```

Fenced file blocks are accepted for new files only:

````text
```python file=src/new_file.py
print("hello")
```
````

For existing files, prefer canonical SEARCH/REPLACE blocks because they force the model to show the exact old text being replaced.
