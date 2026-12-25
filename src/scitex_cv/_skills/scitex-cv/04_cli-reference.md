---
description: |
  [TOPIC] CLI reference
  [DETAILS] `scitex-cv` noun-verb commands: `tables read`, `models list`,
  `models fetch`, `intake run|sync|publish|status`, `dev list-python-apis`, `mcp list-tools`. Each wraps the
  Python API of the same name.
tags: [scitex-cv-cli-reference]
---

# CLI reference

```
scitex-cv tables read <image|pdf> [--page N] [--dpi 300] [--engine auto|rapid]
                                  [--no-detect] [--models-dir DIR] [--json]
scitex-cv models list  [--dir DIR] [--json]      # exit 1 if a file is missing
scitex-cv models fetch [--dir DIR] [--force] [--json]
scitex-cv intake run    [--budget S] [--limit N] [--no-sync] [--no-publish] [--dry-run] [--json]
scitex-cv intake sync   [--dry-run] [--json]
scitex-cv intake publish [--all] [--dry-run] [--json]
scitex-cv intake status [--json]                 # exit 1 when it stands still
scitex-cv intake show-example
scitex-cv intake install-timer|remove-timer [--dry-run] [--yes] [--json]
scitex-cv dev list-python-apis [-v|-vv|-vvv] [--json]
scitex-cv mcp list-tools [--json]                # none registered yet
scitex-cv skills list|get <name>|install [--dest DIR]
scitex-cv --help-recursive
python -m scitex_cv ...                          # same CLI
```

| Command | Python API |
|---|---|
| `tables read` | `scitex_cv.read_tables` (PDF pages rendered with pymupdf first) |
| `models list` | `scitex_cv._tables.list_models` |
| `models fetch` | `scitex_cv._tables.fetch_models` — the only network access |

`tables read --json` prints `{"source", "page", "seconds", "tables": [Table.to_dict()]}`.
`--engine vlm` is API-only: it needs a Python callable.

See [05_read-tables.md](05_read-tables.md) for setup, engines and checks, and
[06_document-intake.md](06_document-intake.md) for the intake.
