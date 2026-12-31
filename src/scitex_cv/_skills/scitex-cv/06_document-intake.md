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
mkdir -p ~/.scitex/cv
grep -n '^intake:' ~/.scitex/cv/config.yaml   # there already? then edit that one
scitex-cv intake show-example >> ~/.scitex/cv/config.yaml  # only if not, then edit
scitex-cv intake sync --dry-run
scitex-cv intake run
scitex-cv intake install-timer          # prints the units
scitex-cv intake install-timer --yes    # writes them, starts the timer
```

A key that is there twice in the `intake` section, or the section itself, is
refused: YAML would take the last one without a word.

Needs a Surya llama-server for the OCR, and for a source with `host`: a key for
ssh, GNU `find` and `tar` there, a POSIX login shell. `root` must be on a file
system with Unix permissions.

A user timer stops when its user logs out, and does not start after a reboot,
unless lingering is on: `loginctl enable-linger`, once per machine.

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

- Sources are only read. Nothing is deleted there, nor in `raw/`: when a name is
  used again, the first scan becomes `<name>.kept-<hash8>.pdf`.
- Files are 0600 and folders 0700, also on the publish host. `root` itself is
  closed to other users by the first run.
- `publish.folder_mode: "0750"` lets the group read on the publish host, `"0755"`
  everybody. It is for new folders, and for every file that is sent. A folder
  that is there keeps its mode and its owner. Set it before the first run when
  another account reads there: a file sent with the default is closed to it.
- A file is fetched when an earlier run saw it with the same size and time, at
  least `min_age_seconds` (30) ago. So a new scan waits for the second run. 0
  takes files at first sight, for a source that only holds finished ones.
- A file that keeps changing is not fetched. `status` counts the waiting ones.
- A source that is off is said and does not fail the run for `max_off_hours`
  (24, per source). After that it does, because a mistyped host looks the same.
  One that answers with a wrong folder or login fails the run at once (exit 3),
  after everything else is done.
- A document that fails is reported, the next one is taken. One whose turn
  brought nothing waits behind all others. Within a document, new pages come
  first and then the one tried longest ago.
- A run in which readings fail sends a test page to the OCR server, as large as
  a real page. Only when its words do not come back is the server to blame, and
  not the paper. The same page is sent before a page that came back without
  text is settled, so a server that answers and reads nothing settles none.
- Text that was published is never replaced by nothing.
- Never published, and counted by `intake status`: images (JPG, PNG, TIFF are
  read, and have no pages to split), and PDFs whose pages cannot be counted
  because they are damaged or encrypted.
- Every page and band is on disk before the next, so an interrupt costs little.
- Proposals move nothing. Without `filing_rules` there are none.
- What could not be sent to the publish host is sent by a later run, folder by
  folder. A file you put into a folder there stays. A host that is off for
  `publish.max_off_hours` (24) is no fault.
- `intake run --no-sync` keeps what the last fetch found wrong.
- Every run hashes all of `raw/`, so its cost grows with the archive. Move old scans out of `raw/` when that hurts.
  `staging/` keeps them.

`intake run` exits 0, 2 (the OCR endpoint does not answer, or reads nothing) or
3 (a hand is needed, or the run stopped). `intake status` exits 1 with a line
`PROBLEM: ...` for each reason:

- no run succeeded within `max_age_hours`
- files could not be staged, or the run stopped
- the OCR server answers and reads nothing, or no document could be worked on
- six runs in a row tried two or more documents and read no page of any:
  refused, slower than `slice_seconds`, or failed on their pages. A file that
  cannot be opened does not count
- publishing failed in three runs in a row, or its host is away for more than
  `publish.max_off_hours`
- a source is away for more than `max_off_hours`
- files of a source could not be fetched in three runs in a row
- a file has been changing for more than six hours

`status` also names the documents of which no folder could be built, as
`not built`.

Let something you look at call it: a timer that stopped cannot report itself.

## Getting rid of wrong text

Text a model made up stays published when you delete only its sidecar. For a
document `staging/<name>.pdf` (`meta.json` of its folder has it as `staged_name`),
between two runs:

1. Delete `staging/<name>.pdf.scitex-cv-ocr.json` and
   `staging/<name>.pdf.docs-bands.json`. The PDF stays.
2. Delete its folder in `published/`, here and not on the publish host.

The next run reads it again and replaces the copy on the publish host, with
empty text until the reading is there.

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
