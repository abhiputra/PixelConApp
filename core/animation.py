"""
core/animation.py
-----------------
Bridge between the PixelForge pipeline and the pixelmotion loop engine.

Why not just animate the finished RESULT image? Because the pipeline dithers
at full resolution, AFTER pixelation: the dither dots are smaller than one
pixel block, so a block isn't a single color and can't be moved cleanly.

Instead the source is shrunk to the pixel grid first (one block = one pixel)
and the palette / dither / color grade / shader stages run on that tiny image.
Same settings, but every block is one solid color. The static FX stage is
skipped, since pixelmotion has its own animated versions of those effects.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np
from PIL import Image

from core.pipeline import FXConfig, PipelineConfig, run_pipeline
from core.pixelate import get_pixel_resolution
from pixelmotion import Scene
from pixelmotion.layers import cut_out

# A 1080px-wide video needs at least 2x2 screen pixels per block to keep its
# colors (H.264 stores one color sample per 2x2), so 540 blocks is the ceiling.
MAX_GRID = 540


@dataclass(frozen=True)
class AnimationBase:
    """The still picture, on the pixel grid, ready to be split into layers."""

    flat: np.ndarray                      # (H, W, 3) what the user sees
    background: np.ndarray | None = None  # only when a character PNG is loaded
    mask: np.ndarray | None = None        # ditto: which blocks are character

    def scene(self, selection: np.ndarray | None = None) -> Scene:
        """Layers from the character PNG if there is one, else from `selection`."""
        if self.background is not None:
            return Scene(self.background, cut_out(self.flat, self.mask))
        has_selection = selection is not None and selection.any()
        return Scene.from_image(self.flat, selection if has_selection else None)


def build_base(
    source: Image.Image,
    config: PipelineConfig,
    character: Image.Image | None = None,
    should_cancel=None,
) -> AnimationBase:
    """
    Run the pipeline on the pixel grid.

    With a character PNG, the character is composited onto the source first so
    both layers share one palette. The clean background is rendered separately.

    Raises:
        ValueError: grid too large, or an unusable character image.
        PipelineCancelled: should_cancel() returned True.
    """
    grid = get_pixel_resolution(source, config.pixel_size)
    if max(grid) > MAX_GRID:
        needed = math.ceil(max(source.size) / MAX_GRID)
        raise ValueError(
            f"{grid[0]}x{grid[1]} blocks is too detailed to animate. "
            f"Set Block Size to {needed} or more."
        )

    if character is None:
        return AnimationBase(_render_grid(source, grid, config, should_cancel)[0])

    character = _fit_character(character, source.size)
    alpha = np.array(character.getchannel("A").resize(grid, Image.Resampling.BOX))
    mask = alpha >= 128
    if mask.all():
        raise ValueError("The character image has no transparent area.")
    if not mask.any():
        raise ValueError("The character image is empty (or too small for this Block Size).")

    combined = source.convert("RGBA")
    combined.alpha_composite(character)
    flat, palette = _render_grid(combined.convert("RGB"), grid, config, should_cancel)
    same_palette = replace(config, custom_palette=list(palette))
    background, _ = _render_grid(source, grid, same_palette, should_cancel)
    return AnimationBase(flat, background, mask)


def _render_grid(image, grid, config, should_cancel) -> tuple[np.ndarray, list]:
    small = image.convert("RGB").resize(grid, Image.Resampling.BOX)
    on_grid = replace(config, pixel_size=1, export_scale=1, fx=FXConfig())
    result, palette = run_pipeline(small, on_grid, should_cancel=should_cancel)
    return np.array(result.convert("RGB")), palette


def _fit_character(character: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Match the source size. Imports over 2048px were already shrunk by the app."""
    character = character.convert("RGBA")
    if character.size == size:
        return character
    ratio = (character.width / character.height) / (size[0] / size[1])
    if abs(ratio - 1) > 0.01:
        raise ValueError(
            f"The character image ({character.width}x{character.height}) must have the "
            f"same proportions as the source ({size[0]}x{size[1]})."
        )
    return character.resize(size, Image.Resampling.LANCZOS)
