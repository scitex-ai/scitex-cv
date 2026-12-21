---
description: |
  [TOPIC] CLI reference
  [DETAILS] `scitex-cv` noun-verb commands: `tables read`, `models list`,
  `models fetch`, `dev list-python-apis`, `mcp list-tools`. Each wraps the
  Python API of the same name.
tags: [scitex-cv-cli-reference]
---

# CLI reference

```
scitex-cv tables read <image|pdf> [--page N] [--dpi 300] [--engine auto|rapid]
                                  [--no-detect] [--models-dir DIR] [--json]
scitex-cv models list  [--dir DIR] [--json]      # exit 1 if a file is missing
scitex-cv models fetch [--dir DIR] [--force] [--json]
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

See [05_read-tables.md](05_read-tables.md) for setup, engines and checks.
