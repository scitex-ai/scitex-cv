"""Render a film from a synthetic image with `python examples/film.py OUTPUT`."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw

from scitex_cv import build_film


def make_example(folder):
    """Create synthetic scene assets and return the JSON manifest path."""
    folder.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (480, 260), "#f6f9fb")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((35, 35, 445, 225), radius=18, outline="#142f49", width=4)
    draw.rectangle((90, 100, 350, 160), fill="#00788a")
    image.save(folder / "chart.png")
    manifest = folder / "storyboard.json"
    manifest.write_text(
        json.dumps(
            {
                "chapters": [
                    {
                        "title": "Chart",
                        "scenes": [
                            {
                                "image": "chart.png",
                                "say": "A single bar.",
                                "seconds": 0.8,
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
