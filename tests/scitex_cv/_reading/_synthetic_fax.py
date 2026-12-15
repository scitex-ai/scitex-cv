"""A synthetic Japanese FAX order form with known text and field boxes.

Drawn at FAX "fine" resolution (A4, 200 dpi), thresholded to black/white
and saved as a CCITT G4 TIFF, the way a received FAX arrives. Field boxes
are in mm from the top-left corner, matching where the values are drawn.
"""

from __future__ import annotations

from pathlib import Path

DPI = 200
A4_PX = (round(210 / 25.4 * DPI), round(297 / 25.4 * DPI))
FONTS = (
    "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf",
    "/usr/share/fonts/truetype/fonts-japanese-gothic.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
)

TITLE = "注文書"
#: (label, value, value box in mm [left, top, right, bottom], extra spec)
FIELDS = [
    ("会社名", "株式会社山田商店", [60, 45, 190, 57], {}),
    ("電話番号", "03-1234-5678", [60, 65, 190, 77], {"charset": "0123456789-"}),
    ("品名", "コピー用紙", [60, 85, 190, 97], {}),
    ("数量", "12", [60, 105, 190, 117], {"charset": "0123456789"}),
    ("備考", "", [60, 125, 190, 137], {}),
]
EXPECTED = {label: value for label, value, _, _ in FIELDS}


def expected_page_text() -> str:
    """The page as printed, one line per row, without spaces."""
    return "\n".join([TITLE] + [label + value for label, value, _, _ in FIELDS])


def find_font():
    return next((f for f in FONTS if Path(f).is_file()), None)


def _px(mm: float) -> int:
    return round(mm / 25.4 * DPI)


def template() -> dict:
    return {
        "name": "order-form",
        "min_confidence": 70,
        "fields": [
            {"name": label, "page": 1, "box": box, **extra}
            for label, _, box, extra in FIELDS
        ],  # fmt: skip
    }


def make_form(path: Path, font_path: str) -> Path:
    """Write the form as a 1-bit G4 TIFF at 200 dpi; return ``path``."""
    from PIL import Image, ImageDraw, ImageFont

    page = Image.new("L", A4_PX, 255)
    draw = ImageDraw.Draw(page)
    big = ImageFont.truetype(font_path, round(20 / 72 * DPI))
    body = ImageFont.truetype(font_path, round(14 / 72 * DPI))
    draw.text((_px(20), _px(18)), TITLE, fill=0, font=big)
    for label, value, (left, top, right, bottom), _ in FIELDS:
        draw.text((_px(20), _px(top + 1.5)), label, fill=0, font=body)
        if value:
            draw.text((_px(left + 2), _px(top + 1.5)), value, fill=0, font=body)
        draw.line((_px(left), _px(bottom + 1), _px(right), _px(bottom + 1)), fill=0,
                  width=2)  # fmt: skip
    fax = page.point(lambda p: 255 if p > 160 else 0, mode="1")
    fax.save(path, compression="group4", dpi=(DPI, DPI))
    return path


def char_error_rate(expected: str, got: str) -> float:
    """Levenshtein distance / len(expected) (0 when both are empty)."""
    if not expected:
        return 0.0 if not got else 1.0
    row = list(range(len(got) + 1))
    for i, a in enumerate(expected, 1):
        prev, row[0] = row[0], i
        for j, b in enumerate(got, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (a != b))
    return row[-1] / len(expected)
