"""
core/pipeline.py
----------------
The main processing pipeline: connects all stages in sequence.

It has two halves, and STILL and ANIMATE share both:

  make_pixel_art()   on the block grid, ONE pixel per block
      sample colors → adjust → palette → dither
  finish()           on the enlarged picture
      grid FX → enlarge → FX → color grade → shader

STILL runs both once. ANIMATE runs the first half once, moves the result
around, and calls finish() for every frame (see core/animation.py).

Until v1.5 the picture was enlarged first, then snapped to the palette, then
dithered. That broke both the blocks and the dithering, see core/dither.py.

PipelineConfig is the single source of truth for every setting.
"""

from __future__ import annotations

import threading
from dataclasses import astuple, dataclass, field

import numpy as np
from PIL import Image

from core.cells import sample_cells
from core.dither import quantize_grid
from core.fx import STILL, Clock, FXConfig, adjust, apply_fx, apply_grid_fx, color_grade
from core.palette import PRESET_PALETTES, TONE_PALETTES, quantize_palette
from core.pixelate import get_pixel_resolution

__all__ = [
    "AdjustConfig", "ColorGradeConfig", "FXConfig", "PipelineCancelled", "PipelineConfig",
    "PixelArt", "finish", "make_pixel_art", "run_pipeline",
]


class PipelineCancelled(Exception):
    """
    Raised internally when a worker thread requests cancellation mid-run.

    This is cooperative cancellation: the pipeline checks a `should_cancel`
    callback at stage boundaries (and between individual FX passes) and
    bails out early by raising this. It's caught one layer up in
    ProcessingWorker.run() and treated as a quiet stop, not an error.
    """


@dataclass
class ColorGradeConfig:
    """Grading of the FINISHED picture. Leaves the palette."""
    enabled: bool = False
    saturation: float = 1.0
    contrast: float = 1.0
    shadow_tint: tuple = (0, 0, 0)
    highlight_tint: tuple = (0, 0, 0)


@dataclass
class AdjustConfig:
    """Tuning BEFORE the palette is applied. The result keeps palette colors only."""
    brightness: float = 0.0     # -100..100
    contrast: float = 1.0
    saturation: float = 1.0


@dataclass
class PipelineConfig:
    """Complete configuration for one processing run."""
    # Stage 1: Pixelation
    pixel_size: int = 8
    sampling: str = "edge"      # "edge" | "crisp" | "average", see core/cells.py
    line_weight: int = 0        # 0-3, thickens dark lines before sampling
    adjust: AdjustConfig = field(default_factory=AdjustConfig)

    # Stage 2: Palette
    palette_mode: str = "generate"  # "generate" | "preset"
    preset_palette_name: str = "Anime Retro"
    n_colors: int = 32
    quantize_method: str = "kmeans"  # "kmeans" | "median_cut" | "octree"

    # Stage 3: Dithering
    dither_mode: str = "bayer_2x2"
    dither_intensity: float = 0.2   # 0-1
    clean_strays: bool = True       # recolor lone blocks left over from anti-aliasing

    # Stage 4: FX
    fx: FXConfig = field(default_factory=FXConfig)
    color_grade: ColorGradeConfig = field(default_factory=ColorGradeConfig)

    # Custom palette override (from Palette Editor — bypasses quantize + preset)
    # Empty list means "use the normal palette_mode flow"
    custom_palette: list = field(default_factory=list)

    # Shader stage (runs after all FX, before export scale)
    shader_enabled: bool  = False
    shader_source:  str   = ""
    shader_params:  dict  = field(default_factory=dict)

    # Export
    export_scale: int = 1  # 1x, 2x, 4x upscale of the pixel-art resolution


@dataclass(frozen=True)
class PixelArt:
    """The real pixel art: one array element per block, palette colors only."""
    grid: np.ndarray        # (H, W, 3) uint8, shared with the cache: don't modify
    palette: list           # [(r, g, b), ...]

    def image(self) -> Image.Image:
        return Image.fromarray(self.grid)


# ─── Memory of the last results ───────────────────────────────────────────────

class _Recent:
    """
    Keeps the last few results, so dragging an FX slider doesn't sample the
    blocks again. Used by the STILL and ANIMATE threads at the same time.
    """

    def __init__(self, size: int):
        self._size = size
        self._entries: list = []        # newest last: (source, key, value)
        self._lock = threading.Lock()

    def get(self, source, key, make):
        """`source` is compared by identity, `key` by value."""
        with self._lock:
            for i, entry in enumerate(self._entries):
                if entry[0] is source and entry[1] == key:
                    self._entries.append(self._entries.pop(i))
                    return entry[2]
        value = make()      # not under the lock: this is the slow part
        with self._lock:
            self._entries = (self._entries + [(source, key, value)])[-self._size:]
        return value


_cells = _Recent(3)
_pixel_art = _Recent(3)
_shader_cache: dict[str, object] = {}   # source → CompiledShader


# ─── First half: the block grid ───────────────────────────────────────────────

def make_pixel_art(
    image: Image.Image,
    config: PipelineConfig,
    check=lambda label: None,
    grid: "tuple[int, int] | None" = None,
) -> PixelArt:
    """
    Turn a picture into pixel art, one pixel per block.

    The picture object must not be modified afterwards, results are remembered.

    check: called with a label before each stage; may raise to cancel.
    grid:  (width, height) in blocks; by default it follows from pixel_size.
    """
    grid = grid or get_pixel_resolution(image, config.pixel_size)
    check("Sampling blocks...")
    cells = _cells.get(
        image, (grid, config.sampling, config.line_weight),
        lambda: sample_cells(
            np.asarray(image.convert("RGB")), grid, config.sampling, config.line_weight,
            check=lambda: check(None),
        ),
    )
    key = (
        astuple(config.adjust), config.palette_mode, config.preset_palette_name, config.n_colors,
        config.quantize_method, config.dither_mode, config.dither_intensity, config.clean_strays,
        [tuple(c) for c in config.custom_palette],
    )
    return _pixel_art.get(cells, key, lambda: _paint(cells, config, check))


def _paint(cells: np.ndarray, config: PipelineConfig, check) -> PixelArt:
    check("Reducing palette...")
    tuned = config.adjust
    cells = adjust(cells, tuned.brightness, tuned.contrast, tuned.saturation)
    tone = False
    if config.custom_palette:       # from the Palette Editor, highest priority
        palette = [tuple(c) for c in config.custom_palette]
    elif config.palette_mode == "preset":
        name = config.preset_palette_name
        palette = PRESET_PALETTES.get(name, PRESET_PALETTES["Anime Retro"])
        tone = name in TONE_PALETTES
    else:
        _, palette = quantize_palette(
            Image.fromarray(cells), config.n_colors, config.quantize_method
        )

    check("Dithering...")
    index = quantize_grid(
        cells, palette, config.dither_mode, config.dither_intensity,
        tone=tone, clean=config.clean_strays,
    )
    return PixelArt(np.array(palette, dtype=np.uint8)[index], list(palette))


# ─── Second half: the enlarged picture ────────────────────────────────────────

def finish(
    grid: np.ndarray,
    palette: list,
    config: PipelineConfig,
    scale: int,
    clock: Clock = STILL,
    check=lambda label: None,
) -> np.ndarray:
    """
    Enlarge the block grid `scale` times and run every effect on it.

    FX sizes are relative to pixel_size, so the same settings look the same
    when a loop is exported larger or smaller than the still picture.
    """
    check("Applying FX...")
    grid = apply_grid_fx(grid, palette, config.fx, clock)
    arr = grid.repeat(scale, axis=0).repeat(scale, axis=1)
    arr = apply_fx(
        arr, config.fx, clock, scale / max(1, config.pixel_size), check=lambda: check(None)
    )

    check("Color grading...")
    grade = config.color_grade
    if grade.enabled:
        arr = np.array(color_grade(
            Image.fromarray(arr), saturation=grade.saturation, contrast=grade.contrast
        ))

    use_shader = config.shader_enabled and config.shader_source.strip()
    check("Running shader..." if use_shader else "Shader (off)...")
    if use_shader:
        try:
            shader = _compiled(config.shader_source)
            arr = np.array(shader.run(Image.fromarray(arr), config.shader_params, clock.phase))
        except Exception as e:
            # Don't crash the pipeline on shader errors —
            # just skip the stage and log it
            print(f"[Pipeline] Shader stage skipped — {type(e).__name__}: {e}")
    return arr


def _compiled(source: str):
    """Compile a shader once, not on every slider move or animation frame."""
    shader = _shader_cache.get(source)
    if shader is None:
        from core.shader_engine import compile_shader
        shader = compile_shader(source, name="Pipeline Shader")
        for old in list(_shader_cache)[:-7]:
            _shader_cache.pop(old, None)
        _shader_cache[source] = shader
    return shader


# ─── Everything, for a still picture ──────────────────────────────────────────

def run_pipeline(
    image: Image.Image,
    config: PipelineConfig,
    on_progress=None,
    should_cancel=None,
) -> tuple[Image.Image, list]:
    """
    Execute the full processing pipeline on the input image.

    Args:
        image:        Source PIL Image. Must not be modified afterwards.
        config:       PipelineConfig with all settings
        on_progress:  Optional callback(step, total, label). Remembered stages
                      are skipped, so steps can jump.
        should_cancel: Optional callable() -> bool. Checked at every stage
                       boundary and between individual FX passes. This is what
                       makes worker.cancel() actually stop the thread promptly.

    Raises:
        PipelineCancelled: if should_cancel() returns True at a checkpoint.

    Returns:
        (processed PIL Image, palette_colors list). Every block is exactly
        pixel_size wide, so the picture can be up to one block smaller than
        the source.
    """
    steps = [
        "Sampling blocks...", "Reducing palette...", "Dithering...", "Applying FX...",
        "Color grading...", "Running shader...", "Upscaling...", "Done.",
    ]

    def check(label: "str | None"):
        if should_cancel and should_cancel():
            raise PipelineCancelled(f"Cancelled at: {label or 'inside a stage'}")
        if label and on_progress:
            name = "Running shader..." if label.startswith("Shader") else label
            on_progress(steps.index(name) + 1, len(steps), label)

    art = make_pixel_art(image, config, check)
    arr = finish(art.grid, art.palette, config, max(1, config.pixel_size), check=check)
    check("Upscaling...")
    if config.export_scale > 1:
        arr = arr.repeat(config.export_scale, axis=0).repeat(config.export_scale, axis=1)
    check("Done.")
    return Image.fromarray(arr), art.palette
