---
description: |
  [TOPIC] Reading tables from images and image-only PDF pages
  [DETAILS] `scitex_cv.read_tables(image, engine="auto"|"rapid"|"vlm", vlm=None)`
  returns `Table` objects (rows, df, html, bbox, per-cell bbox/text/confidence,
  method, warnings, notes). CPU engine: img2table detection + RapidTable
  SLANet-plus + RapidOCR PP-OCRv6 (ONNX). Consistency checks; optional VLM
  fallback that flags disagreeing cells instead of choosing. Models load from
  `~/.scitex/cv/models` and are fetched only by `scitex-cv models fetch`.
tags: [scitex-cv-read-tables]
---

# Reading tables from images

Use this when a PDF page has **no text layer** (a scan or an exported image)
and you need the table's structure, not just its text. For PDFs, prefer
`scitex_io.load(path, mode="tables", ocr=True)`: it keeps pdfplumber for
pages with a text layer and calls this function for the others.

## Setup (in a dedicated virtual environment)

```bash
python -m pip install 'scitex-cv[tables]'
python -m pip uninstall -y opencv-python opencv-python-headless opencv-contrib-python
python -m pip install --force-reinstall --no-deps opencv-contrib-python-headless
scitex-cv models fetch        # the ONLY network access; SHA-256 checked
scitex-cv models list         # ok / MISSING per file
```

These dependencies ask for different wheels that share the `cv2` directory.
Reinstall the contrib-headless wheel to restore shared files after uninstalling
the others. `pip check` will still report those wheel names as missing. Repeat
the two OpenCV commands after a dependency upgrade.

Models live in `$SCITEX_CV_MODELS_DIR`, else `$SCITEX_DIR/cv/models`
(default `~/.scitex/cv/models`): SLANet-plus (7 MB), PP-OCRv6 det/rec small
(30 MB), the text-direction classifier (0.6 MB). All Apache-2.0. A read never
downloads: a missing file raises `ModelsMissingError` naming the fetch command.

## Python

```python
import scitex_cv as cv

tables = cv.read_tables("page.png")              # engine="auto"
t = tables[0]
t.ok          # True when every consistency check passed
t.warnings    # what failed, e.g. "header count 15 != value count 16: ..."
t.notes       # repairs made, e.g. "joined 2 side-by-side tables ..."
t.rows        # list[list[str]], header rows included
t.df          # DataFrame of strings; header rows become the columns
t.html        # final grid as <table>
t.bbox        # (x1, y1, x2, y2) in input-image pixels
t.cells       # TableCell(row, col, text, bbox, rowspan, colspan, confidence, candidates)
t.method      # "rapid" | "vlm" | "rapid+vlm"
```

Values stay **strings** in `t.df`, so OCR errors are never hidden by a silent
conversion. For numbers, call `t.to_numeric_df()` (every parseable cell as a
float) or `cv.parse_number(text)`: full-width digits, thousands commas, and
`-` `−` `△` `▲` as negative signs are handled; `%` is dropped unscaled;
anything that is not exactly one number returns `None`.

Nothing here knows about a particular table layout (months, indicators,
regions). Map rows and columns to meaning in the calling application.

Input: a path, a PIL image, or a uint8 **RGB** / grayscale array. Arrays from
`cv.load` are BGR: pass `cv.to_rgb(img)`. Render PDF pages at ~300 dpi.
`detect=False` treats the whole image as one table (for an existing crop).

## Engines

| engine | What runs |
|---|---|
| `"rapid"` | CPU only. img2table finds ruled tables; side-by-side tables sharing rows are read separately and joined; SLANet-plus gives the grid and a box per cell; each PP-OCRv6 text box is placed into the grid by the body cells' column/row intervals. |
| `"vlm"` | Your `vlm` callable reads each detected table crop. |
| `"auto"` | `"rapid"`; for a table that fails a check **and** only when `vlm` is given, also ask `vlm` and cross-check. |

`vlm` is any callable `png_bytes -> str` that returns an HTML `<table>`
(surrounding prose or a Markdown fence is ignored). Send it
`cv.VLM_TABLE_PROMPT` with the image. scitex-cv depends on no model client;
wire it to scitex-genai or a local server yourself.

**Disagreement is flagged, never resolved.** Where the CPU engine and the VLM
read a cell differently, the cell's text is cleared, `cell.candidates` holds
`{"rapid": ..., "vlm": ...}`, `df` shows a missing value (`pd.isna`), and a warning names the
cell. If the two grids have different shapes, body rows are aligned by their
row label; rows that cannot be aligned are reported as not cross-checked.

## Checks (each failure is one warning)

- ragged rows (engine HTML rows of different widths)
- a column empty in every row
- header count vs value count (a value column with no header label)
- adjacent header cells repeating the same text (one merged cell)
- a non-numeric cell in a numeric column (`1o9`)
- two numbers in one cell (`1.19 1.19`, merged cells)
- two values glued together (`2026-0942,731`): four digits beside a thousands comma, two decimals in a row, or a month that goes on with an amount (`2026-107,431`)
- OCR confidence below 0.8

## CLI

```bash
scitex-cv tables read scan.png
scitex-cv tables read report.pdf --page 1 --json > tables.json
scitex-cv tables read crop.png --no-detect --engine rapid
```

## Measured

静岡労働局 monthly report, page 1 (image-only, 300 dpi, CPU): one 3-row x
18-period table, 54 of 54 values correct, all checks pass, 4.4 s per page
including detection and model load (2.4 to 3.9 s on the cropped band).

## Limits

- Ruled (bordered) tables only: img2table runs with `borderless_tables=False`.
- Row labels can come back with a Chinese variant glyph (`别` for `別`): the
  OCR model is multilingual. Match labels loosely or check them.
- Rotated pages are not deskewed.
