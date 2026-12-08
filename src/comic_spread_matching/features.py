"""Read-only image adapters and source-orientation seam sampling.

RGB sampling adapted from Mihon Desktop SharedSpreadMatching.kt, revision
3d7652e30698508aa0c17798104037708d879b02 (Apache-2.0).
Modified: Python/Pillow sampling and 16-bit handling; original white alpha composition retained.
See NOTICE and third_party/Apache-2.0.txt. Strip/profile sampling is original.
"""
from contextlib import contextmanager
from collections.abc import Iterator
from typing import cast
from io import BytesIO
from pathlib import Path

from PIL import Image

from .types import ImageFeatures, ImageInput, PageInput

SAMPLE_POINTS = 50
STRIP_WIDTH = 8


@contextmanager
def _open_image(source: ImageInput) -> Iterator[Image.Image]:
    owned = not isinstance(source, Image.Image)
    if isinstance(source, Image.Image):
        image = source
    elif isinstance(source, bytes):
        image = Image.open(BytesIO(source))
    elif isinstance(source, (str, Path)):
        image = Image.open(source)
    else:
        raise TypeError('Expected an image path, encoded bytes, or Pillow image')
    try:
        if getattr(image, 'n_frames', 1) != 1:
            raise ValueError('Only single-frame images are supported')
        if image.width < 1 or image.height < 1:
            raise ValueError('Image dimensions must be positive')
        yield image
    finally:
        if owned:
            image.close()


def get_image_size(source: PageInput) -> tuple[int, int]:
    """Read dimensions without requesting full pixel decoding."""
    if isinstance(source, ImageFeatures):
        return source.width, source.height
    with _open_image(source) as image:
        return image.size


def _sample_edges(image: Image.Image) -> tuple[tuple[tuple[int, int, int], ...], ...]:
    width, height = image.size
    edges = []
    for x in (min(2, width - 1), max(0, width - 3)):
        if 'I;16' in image.mode:
            edges.append(tuple((cast(int, image.getpixel((x, i * height // SAMPLE_POINTS))) // 256,) * 3
                               for i in range(SAMPLE_POINTS)))
            continue
        with image.crop((x, 0, x + 1, height)) as crop:
            with crop.convert('RGBA') as column:
                edge = []
                for i in range(SAMPLE_POINTS):
                    r, g, b, alpha = cast(tuple[int, int, int, int], column.getpixel((0, i * height // SAMPLE_POINTS)))
                    rgb = (r, g, b)
                    edge.append(cast(tuple[int, int, int], tuple((c * alpha + 255 * (255 - alpha) + 127) // 255 for c in rgb)))
                edges.append(tuple(edge))
    return tuple(edges)


def _sample_strips(image: Image.Image, *, width: int = STRIP_WIDTH) -> tuple[tuple[int, ...], ...]:
    image_width, height = image.size
    strips = []
    for box in ((0, 0, min(width, image_width), height),
                (max(0, image_width - width), 0, image_width, height)):
        with image.crop(box) as strip:
            if 'I;16' in image.mode:
                with strip.resize((1, SAMPLE_POINTS), Image.Resampling.BOX) as reduced:
                    samples = tuple(cast(int, reduced.getpixel((0, y))) // 256 for y in range(SAMPLE_POINTS))
            else:
                with strip.convert('RGBA') as rgba, Image.new('RGBA', strip.size, 'white') as white:
                    with Image.alpha_composite(white, rgba) as composed, composed.convert('L') as gray:
                        with gray.resize((1, SAMPLE_POINTS), Image.Resampling.BOX) as reduced:
                            samples = tuple(cast(int, reduced.getpixel((0, y))) for y in range(SAMPLE_POINTS))
            strips.append(samples)
    return tuple(strips)


def extract_features(image: ImageInput) -> ImageFeatures:
    """Extract all reusable seam samples without changing caller-owned pixels."""
    with _open_image(image) as source:
        left_rgb, right_rgb = _sample_edges(source)
        left_strip, right_strip = _sample_strips(source)
        left_profile, right_profile = _sample_strips(source, width=1)
        return ImageFeatures(source.width, source.height, left_rgb, right_rgb,
                             left_strip, right_strip, left_profile, right_profile)
