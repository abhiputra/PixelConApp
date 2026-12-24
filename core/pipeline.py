"""
core/pipeline.py
----------------
The main processing pipeline — connects all stages in sequence.

Full stage order:
  Import → Pixelate → Quantize/Palette → Dither → FX Chain
         → Color Grade → Shader Script → Export Scale → Output

Each stage is a pure function on PIL Images.
PipelineConfig is the single source of truth for every setting across
all stages, including the optional shader and custom palette overrides.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional
from PIL import Image

from core.pixelate import pixelate
from core.palette import quantize_palette, apply_preset_palette, PRESET_PALETTES
from core.dither import apply_dither
from core.fx import (
    crt_scanlines, rgb_glitch, bloom,
    ghost_trail, chromatic_aberration,
    vignette, pixelate_noise, color_grade
)

# Cached compiled shader — reused across pipeline runs if source unchanged
_shader_cache: dict[str, object] = {}   # source_hash → CompiledShader


class PipelineCancelled(Exception):
    """
    Raised internally when a worker thread requests cancellation mid-run.

    This is cooperative cancellation: the pipeline checks a `should_cancel`
    callback at stage boundaries (and between individual FX passes) and
    bails out early by raising this. It's caught one layer up in
    ProcessingWorker.run() and treated as a quiet stop, not an error.
    """
    pass


@dataclass
class FXConfig:
    """Settings for each post-processing effect."""
    scanlines_enabled: bool = False
    scanlines_intensity: float = 0.4
    scanlines_spacing: int = 2

    glitch_enabled: bool = False
    glitch_h_offset: int = 3
    glitch_intensity: float = 0.3

    bloom_enabled: bool = False
    bloom_radius: int = 8
    bloom_intensity: float = 0.4

    ghost_enabled: bool = False
    ghost_offset_x: int = 6
    ghost_alpha: float = 0.25

    chroma_ab_enabled: bool = False
    chroma_ab_offset: int = 4

    vignette_enabled: bool = False
    vignette_intensity: float = 0.5

    noise_enabled: bool = False
    noise_intensity: float = 0.06


@dataclass
class ColorGradeConfig:
    enabled: bool = False
    saturation: float = 1.0
    contrast: float = 1.0
    shadow_tint: tuple = (0, 0, 0)
    highlight_tint: tuple = (0, 0, 0)


@dataclass
class PipelineConfig:
    """Complete configuration for one processing run."""
    # Stage 1: Pixelation
    pixel_size: int = 8

    # Stage 2: Palette
    palette_mode: str = "generate"  # "generate" | "preset"
    preset_palette_name: str = "Anime Retro"
    n_colors: int = 32
    quantize_method: str = "median_cut"  # "median_cut" | "octree" | "kmeans"

    # Stage 3: Dithering
    dither_mode: str = "floyd_steinberg"
    dither_intensity: float = 1.0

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


def run_pipeline(
    image: Image.Image,
    config: PipelineConfig,
    on_progress=None,
    should_cancel=None,
) -> tuple[Image.Image, list]:
    """
    Execute the full processing pipeline on the input image.

    Stage order:
      1  Pixelate
      2  Palette (generate | preset | custom)
      3  Dither
      4  FX chain
      5  Color grade
      6  Shader script  (optional)
      7  Export scale
      8  Finalize

    Args:
        image:        Source PIL Image
        config:       PipelineConfig with all settings
        on_progress:  Optional callback(step, total, label)
        should_cancel: Optional callable() -> bool. Checked at every stage
                       boundary (and between individual FX passes). If it
                       returns True, raises PipelineCancelled to abort
                       early instead of running the remaining stages.
                       This is what makes worker.cancel() actually stop
                       the thread promptly instead of just suppressing
                       the final signal after the whole pipeline finishes.

    Raises:
        PipelineCancelled: if should_cancel() returns True at a checkpoint.

    Returns:
        (processed PIL Image, palette_colors list)
    """
    TOTAL_STEPS = 8
    step = 0

    def _check_cancel(where: str):
        if should_cancel and should_cancel():
            raise PipelineCancelled(f"Cancelled at: {where}")

    def progress(label: str):
        nonlocal step
        # Check BEFORE starting the next unit of work — this is what bounds
        # the worst-case "still running after cancel()" window to roughly
        # one stage's duration instead of the whole remaining pipeline.
        _check_cancel(label)
        step += 1
        if on_progress:
            on_progress(step, TOTAL_STEPS, label)

    # ── Stage 1: Pixelate ──────────────────────────────────────────────────
    progress("Pixelating...")
    img = pixelate(image, config.pixel_size)

    # ── Stage 2: Palette ───────────────────────────────────────────────────
    progress("Reducing palette...")

    if config.custom_palette:
        # Custom palette from the Palette Editor — highest priority
        palette_colors = list(config.custom_palette)
        img = apply_preset_palette(img, palette_colors)

    elif config.palette_mode == "preset":
        palette_colors = PRESET_PALETTES.get(
            config.preset_palette_name,
            PRESET_PALETTES["Anime Retro"]
        )
        img = apply_preset_palette(img, palette_colors)

    else:  # "generate"
        img, palette_colors = quantize_palette(
            img,
            n_colors=config.n_colors,
            method=config.quantize_method,
        )

    # ── Stage 3: Dithering ─────────────────────────────────────────────────
    progress("Dithering...")
    img = apply_dither(
        img,
        palette_colors,
        mode=config.dither_mode,
        intensity=config.dither_intensity,
    )

    # ── Stage 4: FX Chain ──────────────────────────────────────────────────
    progress("Applying FX...")
    fx = config.fx

    # Extra checkpoints between individual FX passes — this is the stage
    # users hammer hardest (dragging an effect slider re-triggers the full
    # pipeline on every debounced tick), so it gets the finest granularity.
    if fx.scanlines_enabled:
        img = crt_scanlines(img, fx.scanlines_intensity, fx.scanlines_spacing)
        _check_cancel("FX: scanlines")
    if fx.bloom_enabled:
        img = bloom(img, fx.bloom_radius, fx.bloom_intensity)
        _check_cancel("FX: bloom")
    if fx.glitch_enabled:
        img = rgb_glitch(img, fx.glitch_h_offset, 0, True, fx.glitch_intensity)
        _check_cancel("FX: glitch")
    if fx.chroma_ab_enabled:
        img = chromatic_aberration(img, fx.chroma_ab_offset)
        _check_cancel("FX: chromatic aberration")
    if fx.ghost_enabled:
        img = ghost_trail(img, fx.ghost_offset_x, 2, fx.ghost_alpha)
        _check_cancel("FX: ghost trail")
    if fx.vignette_enabled:
        img = vignette(img, fx.vignette_intensity)
        _check_cancel("FX: vignette")
    if fx.noise_enabled:
        img = pixelate_noise(img, fx.noise_intensity)
        _check_cancel("FX: noise")

    # ── Stage 5: Color Grading ─────────────────────────────────────────────
    progress("Color grading...")
    cg = config.color_grade
    if cg.enabled:
        img = color_grade(img, saturation=cg.saturation, contrast=cg.contrast)

    # ── Stage 6: Shader Script ─────────────────────────────────────────────
    progress("Running shader..." if config.shader_enabled else "Shader (off)...")
    if config.shader_enabled and config.shader_source.strip():
        try:
            # Cache compiled shaders keyed by source hash to avoid re-compiling
            # the same script on every pipeline run (every slider move)
            source_key = str(hash(config.shader_source))
            if source_key not in _shader_cache:
                from core.shader_engine import compile_shader
                _shader_cache[source_key] = compile_shader(
                    config.shader_source, name="Pipeline Shader"
                )
                # Trim cache to last 8 unique shaders
                if len(_shader_cache) > 8:
                    oldest_key = next(iter(_shader_cache))
                    del _shader_cache[oldest_key]

            shader = _shader_cache[source_key]
            img = shader.run(img, config.shader_params)

        except Exception as e:
            # Don't crash the pipeline on shader errors —
            # just skip the stage and log it
            print(f"[Pipeline] Shader stage skipped — {type(e).__name__}: {e}")

    # ── Stage 7: Export Scale ──────────────────────────────────────────────
    progress("Upscaling...")
    if config.export_scale > 1:
        w, h = img.size
        img = img.resize(
            (w * config.export_scale, h * config.export_scale),
            Image.Resampling.NEAREST,
        )

    # ── Stage 8: Finalize ──────────────────────────────────────────────────
    progress("Done.")
    return img, palette_colors
