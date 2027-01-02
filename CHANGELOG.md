# Changelog

All notable changes to `scitex-cv` are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.8.4] — 2027-01-02

### Fixed

- Only the writer of a memo can change its text, time or pin. Other reviewers with write access can mark it done or reopen it.
- The memo editor shows the character count near the limit. It keeps the full draft and explains how to shorten or split it when it is too long to save.

## [0.8.3] — 2027-01-02

### Added

- The hosted film picker opens films with one tap and shows the duration and open memo count. Japanese and English editions share a row.
- Signed-in reviewers can delete their own memos after confirming.

### Fixed

- Saved memos remain selectable while a film loads or when it cannot play.

## [0.8.2] — 2027-01-02

### Fixed

- On phones, the film takes about a third of the screen so the memo box and first notes are visible. When the keyboard opens, the film and memo box stay above it.
- The language selector sits beside the filename, and the seek bar shows numbered notes across the full width. Nearby marks stay tappable and crowded groups cycle through their memos.

- The project film list skips hidden folders and `node_modules` and says when it stops after checking 20,000 files and folders.

## [0.8.1] — 2027-01-02

### Added

- Pick a film from the project's MP4 list in the hosted review page.

### Fixed

- The hosted page streams films as they are read and sends at most 4 MiB per range request.
- Hosted notes use the project's usual file permissions when saved.

## [0.8.0] — 2027-01-02

### Added

- Open an MP4 with `scitex-cv annotate FILM.mp4`. Write notes in English or Japanese, pin a spot in the picture, and jump back to a note with its numbered mark. The page saves notes beside the film and remembers your name in the browser.
- Run `scitex-cv export-notes FILM.mp4 OUTPUT_DIR` to share the notes and a still for each note, with the pin drawn where you placed it.
- SciTeX hosts can open the same review page as an app with `scitex-cv[app]`.

### Fixed

- The hosted review page refuses links in project paths when opening films or notes.

## [0.7.4] — 2027-01-01

### Fixed

- Importing the table API warns when OpenCV wheels overlap and shows the `scitex-cv tables repair-opencv` command.
- Docker builds that use Python without a virtual environment can opt in with `scitex-cv tables repair-opencv --system`.

## [0.7.3] — 2027-01-01

### Fixed

- Run `scitex-cv tables repair-opencv` after installing the tables extra to replace overlapping OpenCV wheels with one working headless build.

## [0.7.2] — 2027-01-01

### Changed

- The README starts with a runnable image-generation example and uses the round SciTeX icon.
- The organization CLA workflow handles contributor checks.

### Fixed

- Pull request CI reports required checks for documentation-only and empty diffs.

## [0.7.1] — 2026-12-31

The first published version with everything listed under 0.7.0, which was
tagged but never uploaded to PyPI.

### Fixed

- The repository held a leftover pointer to a work folder, which stopped the
  release at the checkout.

## [0.7.0] — 2026-12-31

### Added

- `scitex-cv film` builds chaptered videos, subtitles and review sheets from storyboards and checks chapter bridges, audio and picture quality.

- **`scitex-cv intake`: unattended reading of scanned documents** (extra `intake`). `intake run` fetches new files from a list of folders (this machine or over ssh, only read), gives each a name from its time and content hash, reads it with `read_document`, looks again at unread pages cut into bands, proposes a place by rules you supply, and publishes text and page PDFs. `intake status` counts documents and documents without text, and exits 1 when no run succeeded for 24 hours or something needs a hand. Files are readable by their owner only, here and on the publish host (`publish.folder_mode` opens new folders there). `intake install-timer` writes a systemd user timer. Settings are the `intake` section of `config.yaml`. See skill page `06_document-intake`.
- `read_document(confirm=...)`: a callable asked before a page that came back without characters is settled. When it raises, the page stays unread.

### Fixed

- Film rendering and inspection use system FFmpeg or the executable from the `film` extra.

- Two values read as one because their columns touch (`2026-0942,731`) give a warning also when the whole column is read that way. Until now only a neighbour that was a proper number brought it up, so such a table passed as consistent.
- A sidecar cut off inside a multi-byte character is redone like any other damaged one. `read_document` raised `UnicodeDecodeError` for it.
- `read_document`: a resumed document that is interrupted keeps the text of every page read before. The interim sidecar marked the pages after the current one as not processed, and their text was gone. Pages that failed or were interrupted before are now read after the others, the one tried longest ago first. The sidecar has a new key `tried` for that, older ones are read as before.

## [0.6.0] — 2026-12-24

### Added

- **`locate_text`: where the lines of text are on a picture, asked of a vision-language model.** The caller passes the model as a callable, as for `read_tables`; `VLM_TEXT_PROMPT` and `VLM_TEXT_SCHEMA` are what it should send. Rectangles come back in pixels. An answer of another form raises `UnreadableAnswer` with the reason and is never repaired. The words beside the rectangles are a by-product: asked for both at once, a model reads worse than asked for the text alone. An empty list means that the model reported no text, not that there is none.

### Fixed

- The package ships its list of command words (`_cli_audit_dict.yaml`). Without it the audit of a package that mounts these commands, such as `scitex`, fails on the word `cv`.
- Running the tests no longer writes a `.pth` file into the site-packages of the
  environment. That file stayed there afterwards, and every start of Python printed
  an error where `coverage` was not installed. Child processes are now measured by
  coverage's own setting in `pyproject.toml`.

## [0.5.2] — 2026-12-23

### Fixed

- **`read_tables` works from a read-only installation.** `rapid_table` creates an empty `models` folder beside its own code when it is imported, so in a container with read-only packages every reading failed with `Read-only file system`, although all model files were given.
- **`read_tables` sends no usage events.** The official `onnxruntime` wheels for Linux report usage to Microsoft by default (no file contents, according to its Privacy.md). `ORT_DISABLE_TELEMETRY=1` is now set before it is loaded, unless the environment already says something else.

## [0.5.1] — 2026-12-22

### Fixed

- **A table with light grey rules is read as one table.** Only dark pixels counted as lines, so the white space between its columns looked like the gap between two tables, and each column came back as a table of its own. Lines are now measured against the paper, and a space that two or more ruling lines cross is never a gap.

## [0.5.0] — 2026-12-22

### Added

- **`read_tables()` — table structure from an image, for scanned / image-only PDF pages.** Returns `Table` objects with the grid, a DataFrame, HTML, the table box, every cell's box/text/OCR confidence, the method, and warnings. CPU engine: img2table ruling-line detection, RapidTable SLANet-plus structure, RapidOCR PP-OCRv6 text (ONNX, Apache-2.0 weights). On the 静岡労働局 monthly report page 1 it reads 54 of 54 values with every check passing, in 4.4 s per page on CPU.
- **OCR text is placed into the grid by cell geometry**, using the column and row intervals of the body cells. RapidTable's own text matching pasted three year labels into one spanning header cell and `9月 10月` into one cell beside an empty one; each re-placement is listed in `Table.notes`.
- **Side-by-side tables that share their rows are read separately and joined.** Read as one very wide table, the structure model mis-placed whole columns depending on a one-pixel shift of the crop.
- **Consistency checks** (ragged rows, empty column, header count vs value count, repeated header cells, non-numeric value in a numeric column, two numbers in one cell, low OCR confidence). Each failure is a warning; `Table.ok` is true only when there are none.
- **Optional VLM fallback** (`engine="auto"`, `vlm=` a `png_bytes -> html` callable; `VLM_TABLE_PROMPT`). When the CPU reading fails a check, the VLM reads the crop and the two are compared cell by cell. A cell they disagree on is flagged with both candidates and left empty; it is never resolved silently.
- **Local model store, no download at read time.** Models load by explicit path from `$SCITEX_CV_MODELS_DIR` or `~/.scitex/cv/models`. `scitex-cv models fetch` is the only network access and checks SHA-256.
- **`scitex-cv` CLI**: `tables read <image|pdf> [--page N] [--json]`, `models list`, `models fetch`, `dev list-python-apis`.
- **New `tables` extra**, needed by `read_tables()`. Fetch the models once with `scitex-cv models fetch`. See Known issues for its OpenCV packages.
- New `title-card` extra (matplotlib) for the title-card images; matplotlib is now imported only when one is drawn (#34).
- New base dependency: `click`, for the CLI.

### Fixed

- `is_layout_only()` accepts the `SuryaReading` that `ocr_surya()` returns. Any other type now raises a `TypeError` that says what to pass, where it used to raise an `AttributeError` (#27).
- Two processes loading EasyOCR for the first time no longer break each other's model download: a file lock makes the second one wait (#34).
- CI installs exactly the extras each job names, with no fallback to a smaller set, and runs on the current runners (#34). The `read_tables` tests now run in CI with the real models.
- The release workflow builds and publishes on GitHub-hosted runners; the machines it used before are retired.

### Known issues

- **The `tables` extra installs four OpenCV packages that overwrite each other:** `opencv-python`, `opencv-python-headless`, `opencv-contrib-python` and `opencv-contrib-python-headless` all write the same `cv2/` folder, and the last one installed wins. `read_tables()` needs `cv2.ximgproc`, which only the two contrib packages have. If it reports that `cv2.ximgproc` is missing, keep only one:

  ```bash
  pip uninstall -y opencv-python opencv-python-headless opencv-contrib-python
  pip install --force-reinstall --no-deps opencv-contrib-python-headless
  ```

## [0.4.0] — 2026-08-10

### Added

- **`read_document()` — a scanned PDF in, ordered per-page results out, with a resumable JSON sidecar.** Written beside the input under a stable name, so a consumer reads a result without running Python and an interrupted overnight batch resumes where it stopped rather than at page 1. The sidecar is written after *every* page and renamed atomically; one written only at completion would be useless in exactly the case it exists for. New `pdf` extra (`pip install 'scitex-cv[pdf]'`) supplies pymupdf.
- **Four page states — `text` / `blank` / `unreadable` / `error` — because three could not express the requirement.** Only `text` carries characters; the others are `None`, never `""`, since an empty string is precisely the value that cannot distinguish "nothing was written here" from "nothing was recovered". `unreadable` (every rung tried, all layout-only) is a fact about the **page**; `error` (unreachable endpoint, corrupt page) is a fact about the **run**, where the page may be perfectly readable. `attempts` records how many rungs actually ran, so "fell off the end of the ladder" and "died on rung one" never blur — they call for opposite next actions.
- **Blankness is measured from pixels, not asked of the model.** Surya returns layout-only JSON for a blank page *identically* to an unreadable one, so asking it reported a genuinely blank page as `unreadable` after six wasted rungs. Ink coverage settles it before the first inference call: real documents measure 0.049/0.073/0.051 against a blank page at 0.00000, with the threshold at 0.002 — three orders of magnitude of separation, so a measurement rather than a tuned knob. A blank page now costs zero inference calls instead of six, which compounds on scan stacks full of separator sheets.
- **PDF pages with a real text layer skip OCR entirely**, recording `source="pdf-text-layer"` so a caller can tell which path produced the text — faster and more accurate than rendering and re-reading it.

### Changed

- **Each ladder rung rasterizes afresh from the vector source** rather than rasterizing once and resizing per rung. Resampling was measured to change whether the model reads a page *at an identical image-token count*, so this removes a variable rather than adding one. A page is never resampled twice.
- **Resume policy is asymmetric on purpose.** `text` and `blank` are kept; `error` is **always** retried, because the failure described the run and not the page; `unreadable` is kept only under an unchanged ladder, since a stored "cannot be read" that outlives the renderings that produced it is a negative frozen past its evidence — and caching it permanently would mean improving the ladder had no effect on exactly the pages the improvement was for. The sidecar records a ladder fingerprint to make that decidable.

### Fixed

- **A false ownership claim in `_ocr.py`, corrected in place rather than quietly deleted.** It stated "PDF handling deliberately lives elsewhere (scitex-io owns PDF -> image)". Verified against that package's source: scitex-io carries PDF *metadata* only (XMP embed/read) and has no rasterization at all. The claim deferred to an owner that does not exist — it did not merely mislead, it manufactured a handoff nobody performed, with both sides able to believe the other held it. Kept visible as a correction because reading it was enough to stop the work it named.

## [0.3.0] — 2026-08-10

### Added

- **`ocr_surya()` — a second OCR engine, served by llama.cpp's `llama-server`.** Reads a page through the Surya-2 GGUF plus its multimodal projector over HTTP, so it pulls in **no torch**. That is the point: current torch wheels ship no kernels for Pascal cards (a GTX 1070 is `sm_61`; torch 2.13.0+cu130 covers `sm_75`+), while llama.cpp built with `CMAKE_CUDA_ARCHITECTURES=61` runs on the same card. Returns structured layout — text with per-block bounding boxes and semantic labels — rather than a flat string.
- **A render ladder (`SURYA_RENDER_LADDER`), because a single rendering's failure is not the page's failure.** Measured 2026-08-10 across twelve renderings (four resampling filters × three target heights) of two real scanned documents: a crisp page produced text on **12 of 12**, while a soft ScanSnap scan produced text on only **2 of 12**. Neither the filter nor the target size predicts the outcome alone — at a fixed size and *identical* image-token count, `cubic` and `area` recovered the soft scan while `lanczos4` and `linear` did not. So `ocr_surya()` walks the ladder and stops at the first rendering that is not layout-only, reporting which rung won (`rendering`) and how many were tried (`attempts`). This exploits a measured redundancy instead of claiming to understand where the model's OCR/layout boundary lies. The ladder's *order* rests on one soft page and should be re-derived as more arrive; its *structure* does not depend on that order being optimal.
- **`normalize_page(image, height, filter_name)`** — resamples a page so its long edge is `height`, preserving aspect. It is a *normalizer*, not an upscaler: it scales **down** as readily as up, since upscaling a soft scan too far was measured to break recognition that worked smaller. `filter_name` is not cosmetic — see above.
- **`is_layout_only()`** — detects the silent failure above. When Surya cannot read a page it does not error: it returns a JSON array of `{label, bbox, count}` blocks with no characters, arriving with `finish_reason="stop"` and a plausible byte count, so it reads as success to anything that only checks the request completed. `SuryaReading.status` is three-valued (`text` / `layout-only` / `empty`) and `text` is `None` rather than `""` on failure, because an empty string is indistinguishable from a genuinely blank page. The reading reports the size actually sent and deliberately does **not** assert a cause — overshooting and undershooting produce the identical symptom.
- **`torch_build_has_kernels_for_local_gpu()`** — asks whether the *installed torch build* ships kernels for this machine's GPU, which is not the question `torch.cuda.is_available()` answers. Named after torch on purpose so the answer cannot be misapplied to engines on other runtimes (CTranslate2, ONNX Runtime, llama.cpp) whose kernel coverage is their own.

### Fixed

- **`pip install scitex-cv[all]` now actually installs everything public.** The `ocr` extra was missing from `all` (PS-221 §3), so the documented give-me-everything install silently omitted EasyOCR and `scitex_cv.ocr` then raised `ImportError` — a pre-existing gap since the extra was introduced, surfaced by CI on this branch. `all` now references `scitex-cv[dev,docs,ocr]`. This makes `[all]` heavier, since easyocr pulls torch; an `[all]` that does not mean all is the worse surprise. The new Surya engine needs no extra at all — it is an HTTP call.
- **`ocr()` no longer selects a GPU that cannot run the model.** `easyocr.Reader` defaults to `gpu=True` and trusts `torch.cuda.is_available()`, which returns **True** on a GTX 1070 even though this torch build has no `sm_61` kernels — the driver and runtime are fine, only the kernels are missing. `ocr()` now takes `gpu: Optional[bool]`, defaulting to the capability probe above; pass `True`/`False` to override. The reader cache is keyed on `gpu` as well as the language tuple, so an override cannot return the other device's reader.

## [0.2.0] — 2026-06-27

- **BREAKING(deps): switch `opencv-python` → `opencv-python-headless`.** The headless wheel is self-contained (bundles ffmpeg/libpng/openblas/…) and pulls in no X11/OpenGL/GLib system libraries, so scitex-cv installs and imports on a minimal/headless base with **no apt packages required**. scitex-cv uses no GUI cv2 (`imshow` etc.); if you need it, install `opencv-python` yourself.
- feat(system-deps): register a `scitex_dev.system_deps` provider so the SciTeX container build discovers scitex-cv's OS-level needs via the ecosystem aggregator instead of hardcoding them. With headless OpenCV the verified apt set is **empty**, so the provider returns no packages (earlier dev revisions declared `libxcb1`/`libgl1`/`libglib2.0-0` for full opencv-python; headless drops all three).
- perf(import): defer the cv2 import — `import scitex_cv` (and the system-deps provider module) no longer pulls in cv2 at package load (PEP 562 lazy attributes); public functions import cv2 on first use, unchanged.
- test(integration): add a lazy-import gate proving the package and the provider module import without cv2.

## [0.1.5] — 2026-05-26

- test(quality): rewrite tests for PA-307 TQ001/002/003/007 conformance
- ci(codecov): disable PR comments to stop email noise
- ci(quality): replace broken ecosystem-clone template with single-package audit-all
- ci(docs): make sphinx_html commit-back step non-fatal
- docs(sphinx_html): refresh from CI build

## [0.1.4] — 2026-05-19

- quality: subprocess coverage wiring + [dev] completeness
- fix(workflows): resync integrated release pipeline from scitex-dev v0.11.20
- fix(workflows): standardize to scitex-dev canonical set
- ci(release): sync publish-pypi.yml fix
- ci: sync GitHub Releases with PyPI publish
- ci: sync-main.yml — auto-FF main on v\* tag push
- chore(deps): bump scitex-dev pin floor to 0.11.7
- docs: add CHANGELOG.md + CONTRIBUTING.md
- docs(readme): add Architecture + Demo sections
- docs: add skills leaves per SK105-107 standard template
- docs: various documentation improvements

## [0.1.3] — 2025-11-15

- audit: clear all 11 audit warnings
- fix(release-safety): opt-in publish-pypi.yml (workflow_dispatch only)
- fix(skills): strip trailing `<!-- EOF -->` (SK211)
- fix(api): PA501/PA201/PA203 hygiene
- chore(version): switch `__version__` to importlib.metadata

## [0.1.2]

- Initial CHANGELOG entry — see git log for prior history.
