"""Render a film from synthetic scene images with `python examples/film.py OUTPUT`."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw

from scitex_cv import build_film


def make_example(folder):
    """Create synthetic scene assets and return the JSON manifest path."""
    folder.mkdir(parents=True, exist_ok=True)
    for i, color in enumerate(("#00788a", "#b34520")):
        image = Image.new("RGB", (480, 260), "#f6f9fb")
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle(
            (35, 35, 445, 225), radius=18, outline="#142f49", width=4
        )
        draw.rectangle((90, 100, 270 + 80 * i, 160), fill=color)
        image.save(folder / f"view-{i}.png")
    manifest = folder / "storyboard.json"
    manifest.write_text(
        json.dumps(
            {
                "chapters": [
                    {
                        "title": "Growth",
                        "scenes": [
                            {
                                "steps": ["view-0.png", "view-1.png"],
                                "say": "The bar grows across the panel.",
                            }
                        ],
                    },
                    {
                        "title": "Summary",
                        "scenes": [
                            {
                                "card": "Growth complete",
                                "say": "This is the final state.",
                            }
                        ],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", default=Path("film-output"))
    args = parser.parse_args()
    print(build_film(make_example(args.output / "storyboard"), args.output))
