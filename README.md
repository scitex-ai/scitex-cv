# scitex-cv

<p align="center">
  <a href="https://scitex.ai">
    <img src="docs/scitex-icon-navy-inverted.png" alt="SciTeX" width="80">
  </a>
</p>

<p align="center"><b>Small cv2-based image utilities — I/O, transform, filters, drawing.</b></p>

<p align="center">
  <a href="https://scitex-cv.readthedocs.io/">Full Documentation</a> · <code>uv pip install scitex-cv[all]</code>
</p>

<!-- scitex-badges:start -->
<p align="center">
  <a href="https://pypi.org/project/scitex-cv/"><img src="https://img.shields.io/pypi/v/scitex-cv.svg" alt="PyPI"></a>
  <a href="https://pypi.org/project/scitex-cv/"><img src="https://img.shields.io/pypi/pyversions/scitex-cv.svg" alt="Python"></a>
  <a href="https://github.com/ywatanabe1989/scitex-cv/actions/workflows/test.yml"><img src="https://github.com/ywatanabe1989/scitex-cv/actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  <a href="https://codecov.io/gh/ywatanabe1989/scitex-cv"><img src="https://codecov.io/gh/ywatanabe1989/scitex-cv/graph/badge.svg" alt="Coverage"></a>
  <a href="https://scitex-cv.readthedocs.io/en/latest/"><img src="https://readthedocs.org/projects/scitex-cv/badge/?version=latest" alt="Docs"></a>
  <a href="https://www.gnu.org/licenses/agpl-3.0"><img src="https://img.shields.io/badge/license-AGPL_v3-blue.svg" alt="License: AGPL v3"></a>
</p>
<!-- scitex-badges:end -->

---

## Installation

```bash
pip install scitex-cv
```

### Reading tables from scans

Use a dedicated virtual environment. The table dependencies currently require
different OpenCV wheels by name, and pip installs them all into the same
`cv2` directory. Keep only the contrib-headless wheel before using table
detection:

```bash
python -m pip install 'scitex-cv[tables]'
scitex-cv tables repair-opencv
scitex-cv models fetch
```

The repair downloads the replacement before touching the installed wheels,
then installs only OpenCV contrib-headless. `pip check` will still list the
other OpenCV distribution names as missing because the upstream requirements
use those names.

Run `scitex-cv tables repair-opencv` after installing the tables extra or if a dependency upgrade brings back overlapping OpenCV wheels.
When building a Docker image without a virtual environment, run `scitex-cv tables repair-opencv --system` after installing the tables extra in the image's Python.

## Architecture

```
scitex_cv/
├── __init__.py        ← public API (load, save, resize, blur, edge_detect, ...)
├── _io.py             ← image I/O wrappers (PIL / OpenCV backends)
├── _transform.py      ← geometric transforms (resize, crop, rotate)
├── _filters.py        ← blur, sharpen, edge-detect filters
├── _draw.py           ← annotation helpers (draw boxes, text, masks)
├── _ocr.py            ← image → text (EasyOCR; optional `ocr` extra)
├── _document/         ← PDF → text per page, resumable
├── _intake/           ← unattended reading of scanned documents (optional `intake` extra)
└── _tables/           ← image → tables with cell boxes and checks (optional `tables` extra)
```

Thin, opinionated wrapper around PIL + OpenCV — every public name in
`__init__.py` re-exports from one of the five leaf modules above.

## Quick Start

### Generate an image

Save this as `example.py` and run `python example.py` to create `example.png`.

```python
import numpy as np
import scitex_cv as cv

frame = np.zeros((8, 8), dtype=np.uint8)
frame[2:6, 2:6] = 255
cv.save(frame, "example.png")
```

### Process an existing image

```python
import scitex_cv as cv

img = cv.load("input.png")
img = cv.resize(img, scale=0.5)
img = cv.blur(img, ksize=5)
edges = cv.edge_detect(img, method="canny")
cv.save(edges, "edges.png")
```

## 1 Interfaces

<details open>
<summary><strong>Python API</strong></summary>

<br>

```python
import scitex_cv as cv

# I/O
img = cv.load("input.png")
cv.save(img, "out.png")
gray = cv.to_gray(img); rgb = cv.to_rgb(img); bgr = cv.to_bgr(img)

# Transform
cv.resize(img, scale=0.5)
cv.rotate(img, angle=90)
cv.flip(img, direction="horizontal")
cv.crop(img, x=10, y=10, width=100, height=100)
cv.pad(img, top=10, bottom=10, left=10, right=10)

# Filters
cv.blur(img, ksize=5); cv.sharpen(img)
cv.edge_detect(img, method="canny")
cv.threshold(img, thresh=128); cv.denoise(img)

# Drawing
cv.rectangle(img, (5, 5), (30, 30), color=(0, 255, 0))
cv.circle(img, (50, 50), radius=10)
cv.line(img, (0, 0), (100, 100))
cv.arrow(img, (0, 0), (50, 50))
cv.text(img, "label", (10, 30))
cv.polylines(img, points=np.array([[0, 0], [100, 0], [100, 100]]))

# OCR (image → text; requires the optional `ocr` extra: pip install 'scitex-cv[ocr]')
cv.ocr("scan.png")                       # → recognized text (str)
cv.ocr(img, languages=("en",))           # in-memory array, English only
cv.ocr(img, detail=True)                 # → [(bbox, text, confidence), ...]

# Tables (image-only PDF pages; optional `tables` extra, then `scitex-cv models fetch` once)
tables = cv.read_tables("page.png")      # → [Table]; CPU ONNX, no download at read time
tables[0].rows, tables[0].df, tables[0].warnings   # grid, DataFrame, failed checks
cv.read_tables("page.png", vlm=my_vlm)   # VLM fallback; disagreeing cells flagged
```

```bash
scitex-cv tables read report.pdf --page 1 --json
```

```bash
# Unattended reading of scans from several folders (extra `intake`)
scitex-cv intake show-example            # settings: put them in ~/.scitex/cv/config.yaml, once
scitex-cv intake sync --dry-run          # what would be fetched
scitex-cv intake run                     # fetch, read, propose, publish
scitex-cv intake status --json           # exit 1 when it stands still or needs a hand
scitex-cv intake install-timer --yes     # systemd user timer
```

With FFmpeg on PATH or after installing `scitex-cv[film]`, use `scitex-cv film build storyboard.json output` to render a storyboard and `scitex-cv film check output/film.mp4` to inspect it. See the [synthetic example](examples/film.py).

</details>

### Film notes

```bash
scitex-cv annotate review.mp4
scitex-cv export-notes review.mp4 review-notes
```

The first command opens a loopback-only review page. Click the film to pin a
spot or type below it to attach a memo to the current time. Select 日本語 on
the page or start with `--lang ja`. Notes stay in `review.notes.json`, including
the film version, start and end in seconds, an optional normalized box, the text,
the reviewer and the open or done state. On replacing a film, the sidecar keeps
the earlier version's notes. The numbered marks below the seek bar jump to
saved memos. The local review page remembers your name in this browser across
films. To edit the text, time or pin of your own local memos, start the app with
`--by NAME` using the author name saved with the memo.

The second command writes `review-notes/notes.json` and a PNG for each note in
the current film version. Give that directory to the agent reviewing the film.
Export requires FFmpeg or the `film` extra. In Python, use
`scitex_cv.export_film_notes("review.mp4", "review-notes")`.
SciTeX hosts can mount the `film-notes` entry point from `scitex-cv[app]`.
On a host, open a film from the project list. The list shows its length and the
number of open memos saved beside it, including memos for earlier film versions.
Set a display name in `review.film.json` beside `review.mp4`, for example
`{"title": "Microscope review"}`. Files named `review_v01_ja.mp4` and
`review_v01_en.mp4` share one row. Signed-in reviewers can delete their own memos
after confirming. The notes file follows the project folder's usual permissions.

## Environment Variables

| Variable | Default | Purpose |
|---|---|---|
| `SCITEX_CV_MODELS_DIR` | `$SCITEX_DIR/cv/models` (`~/.scitex/cv/models`) | Local ONNX models for `read_tables`. Filled once by `scitex-cv models fetch`; never downloaded at read time. |
| `SCITEX_CV_CONFIG` | `~/.scitex/cv/config.yaml` | Settings of `scitex-cv intake`. |
| `SCITEX_DIR` | `~/.scitex` | Ecosystem-wide user root. |

## Demo

```mermaid
flowchart LR
    F["input.png"] --> L["cv.load()"]
    L --> R["cv.resize(scale=0.5)"]
    R --> B["cv.blur(ksize=5)"]
    B --> E["cv.edge_detect(method='canny')"]
    E --> S["cv.save('edges.png')"]
    S --> O["edges.png"]
```

## Status

Standalone fork of `scitex.cv`. Only deps are numpy + opencv-python.
The umbrella package's `scitex.cv` import path is preserved via a
`sys.modules`-alias bridge.

## Part of SciTeX

`scitex-cv` is part of [**SciTeX**](https://scitex.ai). Install via
the umbrella with `pip install scitex[cv]` to use as
`scitex.cv` (Python) or `scitex cv ...` (CLI).

>Four Freedoms for Research
>
>0. The freedom to **run** your research anywhere — your machine, your terms.
>1. The freedom to **study** how every step works — from raw data to final manuscript.
>2. The freedom to **redistribute** your workflows, not just your papers.
>3. The freedom to **modify** any module and share improvements with the community.
>
>AGPL-3.0 — because we believe research infrastructure deserves the same freedoms as the software it runs on.

## License

AGPL-3.0-only (see [LICENSE](./LICENSE)).

---

<p align="center">
  <a href="https://scitex.ai" target="_blank"><img src="docs/scitex-icon-navy-inverted.png" alt="SciTeX" width="40"/></a>
</p>
