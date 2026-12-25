"""
core/pixelate.py
----------------
Handles the downscale → upscale pixelation pipeline.

The idea is simple: shrink the image to create pixel "blocks",
then upscale with nearest-neighbor to preserve those hard edges.
Think of it like a purposeful aliasing machine — you're throwing away
information in a controlled, artistic way.
"""

from PIL import Image
import numpy as np


def pixelate(image: Image.Image, pixel_size: int) -> Image.Image:
    """
    Downscale then upscale with nearest-neighbor to produce crisp pixel blocks.

    Args:
        image:      Input PIL Image (any mode)
        pixel_size: Size of each "pixel block" in the output (1 = no effect)

    Returns:
        Pixelated PIL Image at the original resolution
    """
    if pixel_size <= 1:
        return image.copy()

    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGB")

    orig_w, orig_h = image.size

    # Downscale using BOX (area-average) — better than bilinear for this
    # because it preserves the "region dominance" of colors, like real scanlines
    small_w = max(1, orig_w // pixel_size)
    small_h = max(1, orig_h // pixel_size)

    small = image.resize((small_w, small_h), Image.Resampling.BOX)

    # Upscale with NEAREST to preserve the hard pixel edges
    pixelated = small.resize((orig_w, orig_h), Image.Resampling.NEAREST)

    return pixelated


def get_pixel_resolution(
    image: "Image.Image | tuple[int, int]", pixel_size: int
) -> tuple[int, int]:
    """Size in blocks, for a picture or its (width, height)."""
    w, h = getattr(image, "size", image)
    return max(1, w // pixel_size), max(1, h // pixel_size)


def pixelate_with_grid(
    image: Image.Image,
    pixel_size: int,
    grid_color: tuple = (0, 0, 0),
    grid_alpha: int = 40,
) -> Image.Image:
    """
    Same as pixelate() but draws subtle grid lines between pixel blocks.
    Useful for making the pixel structure visually explicit in previews.
    """
    pixelated = pixelate(image, pixel_size)

    if pixel_size <= 2:
        return pixelated

    arr = np.array(pixelated.convert("RGBA"), dtype=np.uint8)

    # Draw 1px grid lines at every pixel_size boundary
    r, g, b = grid_color
    for y in range(0, arr.shape[0], pixel_size):
        arr[y, :] = np.array(
            [
                int(arr[y, :, 0] * (255 - grid_alpha) / 255 + r * grid_alpha / 255),
                int(arr[y, :, 1] * (255 - grid_alpha) / 255 + g * grid_alpha / 255),
                int(arr[y, :, 2] * (255 - grid_alpha) / 255 + b * grid_alpha / 255),
                255,
            ],
            dtype=np.uint8,
        )
    for x in range(0, arr.shape[1], pixel_size):
        arr[:, x] = np.array(
            [
                int(arr[:, x, 0] * (255 - grid_alpha) / 255 + r * grid_alpha / 255),
                int(arr[:, x, 1] * (255 - grid_alpha) / 255 + g * grid_alpha / 255),
                int(arr[:, x, 2] * (255 - grid_alpha) / 255 + b * grid_alpha / 255),
                255,
            ],
            dtype=np.uint8,
        )

    return Image.fromarray(arr)
