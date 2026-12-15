---
description: |
  [TOPIC] OCR of scanned and FAX documents, with form fields
  [DETAILS] read_form turns a PDF/TIFF/PNG/JPEG (e.g. a received FAX) into per-page text with 0-100 confidence and, given a box template, named fields. Low-confidence or empty fields get value None plus raw_text and are listed in `review`; never guessed. Deterministic Tesseract (jpn+eng) by default; engine="agentic"|"auto" picks a plug-in registered under the scitex_cv.ocr_engines entry point. Source sha256 and the engine per page/field are recorded.
tags: [scitex-cv-ocr-forms]
---

# OCR of scanned and FAX documents

```python
import scitex_cv

reading = scitex_cv.read_form(
    "fax.tif",                      # PDF, TIFF (multi-page, FAX resolutions), PNG, JPEG, or bytes
    template="order-form.json",     # optional: named boxes -> fields
    engine="ocr",                   # "ocr" (default) | "agentic" | "auto" | plug-in name
    min_confidence=80,              # 0-100; per template / per field overridable
)
reading["pages"][0]["text"], reading["pages"][0]["confidence"]
reading["fields"]    # [{name, value, raw_text, confidence, needs_review, review_reason, engine, box, page}]
reading["review"]    # only the fields a person (or the app's agent) must check
reading["source"]["sha256"], reading["engine"], reading["engine_note"]
```

Template (dict or JSON/YAML file); boxes are `[left, top, right, bottom]`
from the top-left corner, in mm of `page_size_mm` (default A4) or as
`"units": "fraction"`:

```json
{"name": "order-form", "min_confidence": 70,
 "fields": [{"name": "会社名", "page": 1, "box": [60, 45, 190, 57]},
            {"name": "電話番号", "box": [60, 65, 190, 77], "charset": "0123456789-"}]}
```

## Rules

- A field below its threshold, or empty, has `value: None`; its text is in
  `raw_text`. Nothing below the threshold is ever returned as a value.
- `review` is a separate list so the application decides where those
  fields go (a person, or an agent). scitex-cv never escalates.
- Every page and field records `engine` (`name`, `version`, `kind`), so
  deterministic and agentic readings stay distinguishable.

## Engines

- Default `TesseractEngine` (`kind="ocr"`): the local `tesseract` command,
  `apt install tesseract-ocr tesseract-ocr-jpn`. PDF pages need `pymupdf`
  (`scitex-cv[pdf]`) or `pdftoppm`.
- Plug-ins: another package registers a class returning an `OcrEngine`:

  ```toml
  [project.entry-points."scitex_cv.ocr_engines"]
  my-vision = "my_package.engines:MyVisionEngine"
  ```

  `kind = "agentic"` engines are chosen by `engine="agentic"`, or by
  `engine="auto"` when `is_configured()` is true; otherwise `auto` falls
  back to Tesseract and says so in `engine_note`. Endpoints, models and keys
  belong to the plug-in's package; scitex-cv has none and imports no AI SDK.
- `scitex_cv.list_ocr_engines()` lists registered plug-ins;
  `scitex_cv.select_ocr_engine(mode)` resolves one.

## Received FAX -> fields (compose with scitex-notification)

The two packages do not depend on each other; the application joins them:

```python
import scitex_notification as stxn
import scitex_cv

for doc in stxn.receive_documents("~/fax-inbox", transport="fax"):
    reading = scitex_cv.read_form(doc.path, template="order-form.json")
    assert reading["source"]["sha256"] == doc.sha256   # same original
    send_to_people = reading["review"]
```

## EasyOCR models (`scitex_cv.ocr`)

`ocr()` keeps EasyOCR models in `$SCITEX_CV_EASYOCR_DIR`, else
`$EASYOCR_MODULE_PATH`, else `~/.EasyOCR`, and downloads/loads them under a
file lock, so parallel processes sharing one home never race on a download.
