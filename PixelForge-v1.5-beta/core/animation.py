"""
core/animation.py
-----------------
Bridge between the PixelForge pipeline and the pixelmotion loop engine.

STILL and ANIMATE are the same picture. Both start from make_pixel_art() and
both end with finish(). In between, pixelmotion moves the character around:

  STILL     make_pixel_art ───────────────────→ finish(stopped clock)
  ANIMATE   make_pixel_art → bob, ghosting … → finish(clock at frame i)

So every FX of the still works in the loop, and frame 0 IS the still picture
(as long as Ghosting and TV Echo are off).
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np
from PIL import Image

from core.fx import Clock
from core.pipeline import PipelineCancelled, PipelineConfig, finish, make_pixel_art
from core.pixelate import get_pixel_resolution
from pixelmotion import Animation, Scene, Settings, render_frames
from pixelmotion.layers import cut_out

# A 1080px-wide video needs at least 2x2 screen pixels per block to keep its
# colors (H.264 stores one color sample per 2x2), so 540 blocks is the ceiling.
MAX_GRID = 540


@dataclass(frozen=True)
class AnimationBase:
    """The still picture, on the pixel grid, ready to be split into layers."""

    flat: np.ndarray                      # (H, W, 3) everything, before FX
    palette: list
    config: PipelineConfig                # for the FX, which run on every frame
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
    Run the first half of the pipeline: one pixel per block.

    With a character PNG, the character is composited onto the source first so
    both layers share one palette. The clean background is made separately.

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

    def check(label):
        if should_cancel and should_cancel():
            raise PipelineCancelled(label or "animation")

    if character is None:
        art = make_pixel_art(source, config, check)
        return AnimationBase(art.grid, art.palette, config)

    character = _fit_character(character, source.size)
    alpha = np.array(character.getchannel("A").resize(grid, Image.Resampling.BOX))
    mask = alpha >= 128
    if mask.all():
        raise ValueError("The character image has no transparent area.")
    if not mask.any():
        raise ValueError("The character image is empty (or too small for this Block Size).")

    combined = source.convert("RGBA")
    combined.alpha_composite(character)
    everything = make_pixel_art(combined.convert("RGB"), config, check)
    same_palette = replace(config, custom_palette=list(everything.palette))
    background = make_pixel_art(source, same_palette, check)
    return AnimationBase(everything.grid, everything.palette, config, background.grid, mask)


def animate(
    base: AnimationBase,
    selection: "np.ndarray | None",
    settings: Settings,
    fx_motion: float = 1.0,
    should_cancel: "Callable[[], bool] | None" = None,
) -> Animation:
    """
    The finished loop: movement by pixelmotion, look by the still pipeline.

    fx_motion: 0 = the FX stand still like a filter on top, 1 = full movement.
    """
    def check(label):
        if should_cancel and should_cancel():
            raise PipelineCancelled(label or "animation")

    def look(frame: np.ndarray, i: int, scale: int) -> np.ndarray:
        clock = Clock(i, settings.frames, settings.fps, fx_motion, settings.seed)
        big = finish(frame, base.palette, base.config, scale, clock, check)
        if big.shape != (frame.shape[0] * scale, frame.shape[1] * scale, 3):
            raise ValueError("This shader changes the picture size, which can't be animated.")
        return big

    anim = render_frames(base.scene(selection), settings)
    return replace(anim, look=look, workers=min(8, os.cpu_count() or 1))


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
