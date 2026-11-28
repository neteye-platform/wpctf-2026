#!/usr/bin/env python3
"""Organizer build-time tool: render a flag string onto the certificate image.

Run from the challenge root (see `just render-flags`) to produce the committed
flag images under assets/: the REAL flag (from flag.txt) and a DECOY. The build
harness bakes the resulting JPG into the served image — the real flag into the
backend image, the decoy into the player dist/zip. This script and its template
are organizer-only and never ship inside any image.

Reads the flag string from the environment and draws it, in a fixed white
monospace font, into the black banner at the bottom of the template image.
The flag exists only as JPG pixels; no metadata (EXIF/comment) copy is written.

Environment:
  FLAG              the flag string to render (required)
  FLAG_TEMPLATE     source image with the empty black banner
                    (default: assets/empty_flag.jpg)
  FLAG_IMAGE_PATH   destination path for the rendered image
                    (default: assets/flag.jpg)
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# Fixed white monospace face; first match in the container wins, with a
# scalable built-in fallback so rendering never hard-fails on a thin image.
_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/urw-base35/NimbusMonoPS-Bold.otf",
)

# Black banner geometry inside empty_flag.jpg (1408x768): full-width strip at
# the bottom, solid rows ~645..767. Text is centered within it.
_BANNER_TOP = 645
_BANNER_BOTTOM = 767
_MARGIN_X = 70
_MARGIN_Y = 16
_WHITE = (255, 255, 255)


def _load_font(size: int) -> ImageFont.FreeTypeFont:
    for candidate in _FONT_CANDIDATES:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _fit_font(draw: ImageDraw.ImageDraw, text: str, max_w: int, max_h: int):
    # Largest fixed size whose rendered box fits the banner; guarantees the
    # whole flag stays inside the black strip regardless of its length.
    for size in range(84, 11, -2):
        font = _load_font(size)
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        if (right - left) <= max_w and (bottom - top) <= max_h:
            return font
    return _load_font(12)


def render(flag: str, template: Path, dest: Path) -> Path:
    img = Image.open(template).convert("RGB")
    draw = ImageDraw.Draw(img)

    width, _ = img.size
    max_w = width - 2 * _MARGIN_X
    max_h = (_BANNER_BOTTOM - _BANNER_TOP) - 2 * _MARGIN_Y
    center = (width // 2, (_BANNER_TOP + _BANNER_BOTTOM) // 2)

    font = _fit_font(draw, flag, max_w, max_h)
    draw.text(center, flag, font=font, fill=_WHITE, anchor="mm")

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    img.save(tmp, "JPEG", quality=92, optimize=True)
    os.replace(tmp, dest)
    return dest


def main() -> int:
    flag = os.environ.get("FLAG")
    if not flag:
        print("render_flag: FLAG environment variable is required", file=sys.stderr)
        return 1
    template = Path(os.environ.get("FLAG_TEMPLATE", "assets/empty_flag.jpg"))
    dest = Path(os.environ.get("FLAG_IMAGE_PATH", "assets/flag.jpg"))
    if not template.is_file():
        print(f"render_flag: template not found: {template}", file=sys.stderr)
        return 1
    render(flag, template, dest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
