# SemPatch Format

Context Bridge 0.2 accepts SemPatch YAML blocks. Legacy text patches are not accepted by
`apply`; use `migrate-old-patches` once when upgrading old responses.

## Replace

```yaml
--- sempatch ---
file: src/auth.py
language: python
op: replace
selector:
  rule:
    pattern: |
      def login($$$ARGS):
        $$$BODY
replacement: |
  def login($$$ARGS):
      token = refresh_token()
      return token
--- end sempatch ---
```

## Insert Or Delete

`op` may be `replace`, `insert_before`, `insert_after`, `delete`, or `create_file`.

```yaml
--- sempatch ---
file: src/auth.py
language: python
op: delete
selector:
  rule:
    pattern: |
      def obsolete():
        $$$BODY
--- end sempatch ---
```

## Create File

```yaml
--- sempatch ---
file: src/new_file.py
language: python
op: create_file
content: |
  def created():
      return True
--- end sempatch ---
```

## Selector Rules

`selector.rule` is passed to ast-grep. Common forms:

```yaml
selector:
  rule:
    kind: function_definition
```

```yaml
selector:
  rule:
    pattern: |
      async function login($$$ARGS) {
        $$$BODY
      }
```

Selectors must match exactly one node. Use `selector.anchor` to narrow a rule:

```yaml
selector:
  rule:
    kind: function_definition
  anchor:
    inside:
      kind: class_definition
    regex: "login"
```

## Safety Model

- Paths are resolved under the configured root.
- New files require explicit `op: create_file`.
- All file edits are prepared in a ShadowVFS.
- Write mode uses a transaction log under `.context-bridge/txn/<id>/`.
- Commit is skipped if any file fails matching or verification.
- Configured verify hooks run before commit unless `--no-verify` is set.
