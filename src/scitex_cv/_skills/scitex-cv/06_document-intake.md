---
description: |
  [TOPIC] Document intake
  [DETAILS] `scitex-cv intake`: fetch scans from several folders, read them with
  `read_document`, look again in bands, propose a place, publish the text.
  Settings, files, exit codes, the systemd timer, moving from own scripts.
tags: [scitex-cv-document-intake]
---

# Document intake

```bash
pip install 'scitex-cv[intake]'
scitex-cv intake show-example > ~/.scitex/cv/config.yaml   # edit it
scitex-cv intake sync --dry-run
scitex-cv intake run
scitex-cv intake install-timer          # prints the units
scitex-cv intake install-timer --yes    # writes them, starts the timer
```

Needs a Surya llama-server for the OCR, and for a source with `host`: a key for
ssh, GNU `find` and `tar` there, a POSIX login shell.

## Files under `root`

| Path | What |
|---|---|
| `raw/<source>/` | copies of the source folders |
| `staging/YYYYMMDD-HHMMSS_<hash8>.pdf` | one per content, from whichever source |
| `staging/*.scitex-cv-ocr.json` | reading of `read_document` |
| `staging/*.docs-bands.json` | second look, in bands |
| `manifest.jsonl`, `aliases.jsonl` | page sizes and first name, further names |
| `proposals.jsonl` | where each document probably belongs |
| `published/<time>_<name>/` | `text.txt`, `page-NNN.pdf`, `.txt`, `.html`, `meta.json` |
| `.intake/` | state of the runs, files on their way in |

## What to rely on

- Sources are only read. Nothing is deleted there, nor in `raw/`.
- A source that is off is said and does not fail the run. One that answers with
  a wrong folder or login does (exit 3), after everything else is done.
- Files younger than `min_age_seconds` (30) wait for the next run.
- A document that fails is reported, the next one is taken.
- Every page and band is on disk before the next, so an interrupt costs little.
- Proposals move nothing. Without `filing_rules` there are none.
- What could not be sent to the publish host is sent by a later run.

`intake run` exits 0, 2 (OCR endpoint does not answer) or 3. `intake status`
exits 1 when no run succeeded within `max_age_hours`. Let something you look at
call it: a timer that stopped cannot report itself.

## Filing rules

```yaml
sensitive:                 # looked at first, the first match decides
  - {name: insurance, dest: private/insurance, any: [Insurance card]}
rules:
  - {name: invoice, dest: accounting, any: [Invoice, 請求書]}
  - {name: contract, dest: legal, all: [Agreement, Signature], max_pages: 9}
  - {name: card, dest: cards, dateless: true, decides: true,
     geometry: {long_edge_pt: [240, 270], short_edge_pt: [140, 170]}}
```

Whitespace is ignored on both sides. Two matching rules, or no date in the text,
make a document `ambiguous`. `dateless` uses the scan time instead.
