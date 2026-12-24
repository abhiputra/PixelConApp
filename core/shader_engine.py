"""
core/shader_engine.py
---------------------
PixelForge Shader Scripting Engine

Users write Python functions that operate on numpy arrays.
The engine parses @param annotations from docstrings/comments,
builds UI controls automatically, then executes the shader in a
sandboxed namespace with a curated helper API.

Think of this like a mini GLSL, but in Python/numpy —
no GPU required, full access to scipy/cv2 tricks, and
the "compilation step" is just parsing + validation.

Shader anatomy:
─────────────────────────────────────────────────────────────────
  # @param float   intensity  0.0  1.0  0.5   "Effect strength"
  # @param int     radius     1    20   5      "Blur radius"
  # @param color   tint       (0, 200, 255)    "Tint color"
  # @param bool    invert     False            "Invert output"
  # @param select  blend      add,mul,screen   add  "Blend mode"

  def process(arr, p, h):
      '''
      arr : np.float32 (H, W, 3)  — pixel data in [0, 255]
      p   : dict                  — parsed @param values
      h   : ShaderHelpers         — utility functions
      returns: np.float32 (H, W, 3)
      '''
      result = arr.copy()
      ...
      return h.clamp(result)
─────────────────────────────────────────────────────────────────

The process() function signature is fixed. Everything else is
user territory.
"""

from __future__ import annotations

import re
import ast
import math
import traceback
import textwrap
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import numpy as np
from PIL import Image


# ─── Parameter spec ──────────────────────────────────────────────────────────

@dataclass
class ParamSpec:
    """Describes one @param annotation parsed from shader source."""
    ptype:   str        # "float" | "int" | "color" | "bool" | "select"
    name:    str
    default: Any
    minimum: Any  = None
    maximum: Any  = None
    options: list = field(default_factory=list)  # for "select"
    label:   str  = ""

    def coerce(self, value) -> Any:
        """Cast a raw value (from UI) to the correct Python type."""
        if self.ptype == "float":   return float(value)
        if self.ptype == "int":     return int(value)
        if self.ptype == "bool":    return bool(value)
        if self.ptype == "color":   return tuple(int(v) for v in value)
        if self.ptype == "select":  return str(value)
        return value

    def default_dict_value(self) -> Any:
        return self.coerce(self.default)


# ─── Compiled shader ─────────────────────────────────────────────────────────

@dataclass
class CompiledShader:
    name:        str
    source:      str
    params:      list[ParamSpec]
    _fn:         Callable
    description: str = ""

    def run(self, image: Image.Image, param_values: dict) -> Image.Image:
        """Execute the shader against a PIL Image. Returns a new PIL Image."""
        arr = np.array(image.convert("RGB"), dtype=np.float32)
        helpers = ShaderHelpers()

        # Merge defaults with overrides
        merged = {p.name: p.default_dict_value() for p in self.params}
        merged.update({k: v for k, v in param_values.items() if k in merged})

        result = self._fn(arr, merged, helpers)

        if not isinstance(result, np.ndarray):
            raise TypeError(
                f"Shader '{self.name}' returned {type(result).__name__}, "
                f"expected np.ndarray"
            )
        return Image.fromarray(np.clip(result, 0, 255).astype(np.uint8))


# ─── Helper API exposed to shaders ───────────────────────────────────────────

class ShaderHelpers:
    """
    Utility functions available inside every shader as the `h` argument.
    These wrap common numpy/scipy/cv2 operations with sane defaults.
    """

    @staticmethod
    def clamp(arr: np.ndarray, lo: float = 0, hi: float = 255) -> np.ndarray:
        """Clamp array values to [lo, hi]."""
        return np.clip(arr, lo, hi)

    @staticmethod
    def normalize(arr: np.ndarray) -> np.ndarray:
        """Remap array values to [0, 255]."""
        mn, mx = arr.min(), arr.max()
        if mx - mn < 1e-6:
            return arr
        return (arr - mn) / (mx - mn) * 255.0

    @staticmethod
    def blur(arr: np.ndarray, sigma: float = 2.0) -> np.ndarray:
        """Gaussian blur. sigma controls spread."""
        import cv2
        k = max(3, int(sigma * 3) | 1)   # kernel must be odd
        return cv2.GaussianBlur(arr, (k, k), sigma).astype(np.float32)

    @staticmethod
    def sharpen(arr: np.ndarray, amount: float = 1.0) -> np.ndarray:
        """Unsharp mask sharpening."""
        import cv2
        blurred = cv2.GaussianBlur(arr, (5, 5), 1.0).astype(np.float32)
        return arr + (arr - blurred) * amount

    @staticmethod
    def grayscale(arr: np.ndarray) -> np.ndarray:
        """Convert to perceptual grayscale (BT.709 weights), keeps 3 channels."""
        lum = (0.2126 * arr[:, :, 0]
             + 0.7152 * arr[:, :, 1]
             + 0.0722 * arr[:, :, 2])
        return np.stack([lum, lum, lum], axis=2)

    @staticmethod
    def channel(arr: np.ndarray, ch: int) -> np.ndarray:
        """Extract a single channel (0=R, 1=G, 2=B) as (H,W,3)."""
        out = np.zeros_like(arr)
        out[:, :, ch] = arr[:, :, ch]
        return out

    @staticmethod
    def shift(arr: np.ndarray, dx: int = 0, dy: int = 0) -> np.ndarray:
        """Roll the image by dx pixels horizontally and dy vertically."""
        arr = np.roll(arr, dx, axis=1)
        arr = np.roll(arr, dy, axis=0)
        return arr

    @staticmethod
    def edge(arr: np.ndarray) -> np.ndarray:
        """Sobel edge detection, returns magnitude as float32 (H,W,3)."""
        import cv2
        gray = np.mean(arr, axis=2).astype(np.uint8)
        sx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
        sy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        mag = np.sqrt(sx**2 + sy**2)
        mag = mag / (mag.max() + 1e-6) * 255.0
        return np.stack([mag, mag, mag], axis=2)

    @staticmethod
    def mix(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
        """Linear interpolation between arrays a and b."""
        return a * (1.0 - t) + b * t

    @staticmethod
    def blend_add(a: np.ndarray, b: np.ndarray, opacity: float = 1.0) -> np.ndarray:
        """Additive blend."""
        return a + b * opacity

    @staticmethod
    def blend_screen(a: np.ndarray, b: np.ndarray, opacity: float = 1.0) -> np.ndarray:
        """Screen blend mode."""
        an, bn = a / 255.0, b / 255.0
        result = (1.0 - (1.0 - an) * (1.0 - bn)) * 255.0
        return ShaderHelpers.mix(a, result, opacity)

    @staticmethod
    def blend_multiply(a: np.ndarray, b: np.ndarray, opacity: float = 1.0) -> np.ndarray:
        """Multiply blend mode."""
        result = a * b / 255.0
        return ShaderHelpers.mix(a, result, opacity)

    @staticmethod
    def hsl_shift(arr: np.ndarray,
                  hue: float = 0.0,
                  saturation: float = 1.0,
                  lightness: float = 0.0) -> np.ndarray:
        """
        Shift hue (degrees), scale saturation, add lightness.
        Works in HSL space.
        """
        import cv2
        uint = np.clip(arr, 0, 255).astype(np.uint8)
        hls = cv2.cvtColor(uint, cv2.COLOR_RGB2HLS).astype(np.float32)
        hls[:, :, 0] = (hls[:, :, 0] + hue / 2.0) % 180.0
        hls[:, :, 2] = np.clip(hls[:, :, 2] * saturation, 0, 255)
        hls[:, :, 1] = np.clip(hls[:, :, 1] + lightness * 255, 0, 255)
        rgb = cv2.cvtColor(hls.astype(np.uint8), cv2.COLOR_HLS2RGB)
        return rgb.astype(np.float32)

    @staticmethod
    def noise(h: int, w: int,
              lo: float = -32, hi: float = 32,
              seed: int = 0) -> np.ndarray:
        """Generate a (H, W, 3) noise array."""
        rng = np.random.default_rng(seed)
        return rng.uniform(lo, hi, (h, w, 3)).astype(np.float32)

    @staticmethod
    def tint(arr: np.ndarray, color: tuple, strength: float = 0.3) -> np.ndarray:
        """Blend a solid color onto the image."""
        tint_layer = np.full_like(arr, color, dtype=np.float32)
        return arr * (1 - strength) + tint_layer * strength


# ─── Param parser ─────────────────────────────────────────────────────────────

_PARAM_RE = re.compile(
    r"#\s*@param\s+"
    r"(?P<ptype>float|int|color|bool|select)\s+"
    r"(?P<name>\w+)\s+"
    r"(?P<rest>.+)"
)

def parse_params(source: str) -> list[ParamSpec]:
    """
    Parse # @param annotations from shader source code.

    Syntax:
      # @param float   name  min  max  default  "Label"
      # @param int     name  min  max  default  "Label"
      # @param color   name  (r,g,b)            "Label"
      # @param bool    name  True|False          "Label"
      # @param select  name  opt1,opt2,opt3  default  "Label"
    """
    params = []

    for line in source.splitlines():
        m = _PARAM_RE.search(line)
        if not m:
            continue

        ptype = m.group("ptype")
        name  = m.group("name")
        rest  = m.group("rest").strip()

        # Extract optional quoted label at the end
        label = ""
        label_m = re.search(r'"([^"]*)"', rest)
        if label_m:
            label = label_m.group(1)
            rest = rest[:label_m.start()].strip()

        try:
            if ptype in ("float", "int"):
                parts = rest.split()
                mn, mx, default = parts[0], parts[1], parts[2]
                cast = float if ptype == "float" else int
                params.append(ParamSpec(
                    ptype=ptype, name=name, label=label or name,
                    minimum=cast(mn), maximum=cast(mx), default=cast(default),
                ))

            elif ptype == "color":
                # rest should be like  (255, 100, 0)  or  255,100,0
                nums = re.findall(r'\d+', rest)
                color = tuple(int(n) for n in nums[:3])
                params.append(ParamSpec(
                    ptype="color", name=name, label=label or name,
                    default=color,
                ))

            elif ptype == "bool":
                default = rest.strip().lower() not in ("false", "0", "no")
                params.append(ParamSpec(
                    ptype="bool", name=name, label=label or name,
                    default=default,
                ))

            elif ptype == "select":
                parts = rest.split()
                options = [o.strip() for o in parts[0].split(",")]
                default = parts[1] if len(parts) > 1 else options[0]
                params.append(ParamSpec(
                    ptype="select", name=name, label=label or name,
                    options=options, default=default,
                ))

        except (IndexError, ValueError) as e:
            # Bad annotation — skip and don't crash
            pass

    return params


# ─── Compiler / sandbox ───────────────────────────────────────────────────────

# Allowed builtins inside shader scripts
_SAFE_BUILTINS = {
    k: __builtins__[k] if isinstance(__builtins__, dict) else getattr(__builtins__, k)
    for k in [
        "abs", "all", "any", "bool", "dict", "enumerate", "filter",
        "float", "int", "isinstance", "len", "list", "map", "max",
        "min", "print", "range", "round", "sorted", "str", "sum",
        "tuple", "type", "zip",
    ]
    if (isinstance(__builtins__, dict) and k in __builtins__)
    or (not isinstance(__builtins__, dict) and hasattr(__builtins__, k))
}

_SAFE_NAMESPACE = {
    "__builtins__": _SAFE_BUILTINS,
    "np": np,
    "math": math,
}


def compile_shader(source: str, name: str = "Custom") -> "CompiledShader":
    """
    Parse, validate, and compile a shader source string.
    Raises ValueError with a human-readable message on failure.
    """
    # ── Syntax check ─────────────────────────────────────────────────────
    try:
        ast.parse(source)
    except SyntaxError as e:
        raise ValueError(f"Syntax error at line {e.lineno}: {e.msg}")

    # ── Must define process() ─────────────────────────────────────────────
    tree = ast.parse(source)
    fn_names = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    if "process" not in fn_names:
        raise ValueError("Shader must define a function named process(arr, p, h)")

    # ── Execute in sandbox to extract the function ────────────────────────
    namespace = dict(_SAFE_NAMESPACE)
    try:
        exec(compile(source, "<shader>", "exec"), namespace)
    except Exception as e:
        raise ValueError(f"Shader failed to load: {e}")

    fn = namespace.get("process")
    if not callable(fn):
        raise ValueError("process must be a callable function")

    # ── Parse params ──────────────────────────────────────────────────────
    params = parse_params(source)

    # ── Extract description from process() docstring ──────────────────────
    description = ""
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "process":
            if (ast.get_docstring(node)):
                description = ast.get_docstring(node).strip()
            break

    return CompiledShader(
        name=name,
        source=source,
        params=params,
        _fn=fn,
        description=description,
    )


# ─── Built-in example shaders ─────────────────────────────────────────────────

BUILTIN_SHADERS: dict[str, str] = {}

BUILTIN_SHADERS["Neon Glow"] = textwrap.dedent("""
    # @param float intensity  0.1  2.0  0.8   "Glow intensity"
    # @param float radius     1.0  15.0 6.0   "Bloom radius (px)"
    # @param float saturation 0.5  3.0  1.6   "Saturation boost"
    # @param color tint       (0, 200, 255)    "Glow tint color"

    def process(arr, p, h):
        '''
        Screen-space neon bloom with saturation push.
        Bright areas bleed their color outward like an overdriven CRT phosphor.
        Works best on already-vibrant pixel art with dark backgrounds.
        '''
        # Boost saturation first
        saturated = h.hsl_shift(arr, saturation=p['saturation'])

        # Extract bright areas and blur them
        bright = np.clip(saturated - 140, 0, 255)
        glow   = h.blur(bright, sigma=p['radius'])

        # Tint the glow layer
        tint_arr = np.full_like(arr, p['tint'], dtype=np.float32)
        glow_tinted = glow * 0.5 + tint_arr * (glow / 255.0) * 0.5

        # Screen blend back onto saturated image
        result = h.blend_screen(saturated, glow_tinted, opacity=p['intensity'])
        return h.clamp(result)
""").strip()


BUILTIN_SHADERS["Warm Glow"] = textwrap.dedent("""
    # @param float intensity  0.1  2.0  0.9   "Glow intensity"
    # @param float radius     1.0  15.0 7.0   "Bloom radius (px)"
    # @param float warmth     0.0  1.0  0.5   "Global warmth push (R up / B down)"
    # @param float threshold  0.3  0.9  0.55  "Brightness threshold for bloom"
    # @param color tint       (255, 150, 60)   "Glow tint color (warm amber default)"

    def process(arr, p, h):
        '''
        Warm amber glow — golden hour, tungsten bulb, campfire light. The
        counterpart to Neon Glow, but tuned for "cozy" instead of "electric":
        no saturation punch, no cyan bite. Two passes stack together:

          1. A gentle GLOBAL warmth push (every pixel nudged toward red/
             orange, away from blue) — the same trick as the Dusk Grading
             shader, so the whole image reads warmer even before any glow
             is added.
          2. A screen-space BLOOM on just the bright areas, tinted with the
             warm color and blurred outward — this is what actually creates
             the "glow", i.e. light bleeding from bright regions rather than
             a uniform color cast.

        Skipping step 1 and only doing step 2 would just be a recolored
        Neon Glow; the global push is what makes this feel like ambient
        warm light rather than "cyan bloom but orange".
        '''
        # Step 1: global warmth push, done in 0-255 space (this shader's
        # native range) rather than the 0-1 space Dusk Grading uses.
        warmed = arr.copy()
        warmed[:, :, 0] = h.clamp(warmed[:, :, 0] + p['warmth'] * 18.0)
        warmed[:, :, 2] = h.clamp(warmed[:, :, 2] - p['warmth'] * 14.0)

        # Step 2: isolate brightness above threshold (same luminance weights
        # used everywhere else in this file, e.g. h.grayscale), blur it to
        # spread the glow, tint it warm, screen-blend back onto the base.
        thresh_255 = p['threshold'] * 255.0
        lum = 0.2126 * warmed[:, :, 0] + 0.7152 * warmed[:, :, 1] + 0.0722 * warmed[:, :, 2]
        bright = np.clip(lum - thresh_255, 0, 255)
        bright_rgb = np.stack([bright, bright, bright], axis=2)
        glow = h.blur(bright_rgb, sigma=p['radius'])

        tint_arr = np.full_like(arr, p['tint'], dtype=np.float32)
        glow_tinted = glow * 0.35 + tint_arr * (glow / 255.0) * 0.65

        result = h.blend_screen(warmed, glow_tinted, opacity=p['intensity'])
        return h.clamp(result)
""").strip()


BUILTIN_SHADERS["Anime Linework"] = textwrap.dedent("""
    # @param float edge_strength  0.1  3.0  1.2   "Edge line weight"
    # @param float base_mix      0.0  1.0  0.85   "Original image mix"
    # @param color line_color    (20, 10, 40)      "Line color"
    # @param bool  invert_lines  False             "Invert: white lines"

    def process(arr, p, h):
        '''
        Stylized anime-style cel outline effect.
        Detects edges via Sobel operator and draws them as colored linework
        composited onto the base image. Pairs well with a limited palette
        after running the standard pixel+dither pipeline.
        '''
        edges = h.edge(arr)  # (H, W, 3), bright where edges exist

        # Scale and threshold edge mask
        edge_mask = np.clip(edges / 255.0 * p['edge_strength'], 0, 1)

        if p['invert_lines']:
            line_layer = np.ones_like(arr) * 255.0  # white lines
        else:
            line_layer = np.full_like(arr, p['line_color'], dtype=np.float32)

        # Composite: edges darken or draw over base
        base = arr * p['base_mix']
        result = base * (1 - edge_mask) + line_layer * edge_mask
        return h.clamp(result)
""").strip()


BUILTIN_SHADERS["VHS Tape"] = textwrap.dedent("""
    # @param float noise_amount  0.0  1.0  0.25  "Tape noise level"
    # @param int   chroma_bleed  0    12   4     "Color bleed (px)"
    # @param float luma_crush   0.0  0.5  0.15  "Brightness crush"
    # @param int   band_count   0    20   5     "Horizontal glitch bands"
    # @param int   seed         0    999  42    "Random seed"

    def process(arr, p, h):
        '''
        Composite VHS tape artifact simulation.
        Combines chroma bleed (R/B channel misregistration), luma crushing
        (reducing dynamic range like a dupe-generation tape), random noise,
        and horizontal glitch bands for that found-footage retro aesthetic.
        '''
        result = arr.copy()

        # Chroma bleed: shift R right, B left
        bleed = p['chroma_bleed']
        if bleed > 0:
            result[:, :, 0] = np.roll(arr[:, :, 0], bleed, axis=1)
            result[:, :, 2] = np.roll(arr[:, :, 2], -bleed, axis=1)

        # Luma crush: compress dynamic range toward midtones
        crush = p['luma_crush']
        result = result * (1 - crush) + 128.0 * crush

        # Add tape noise
        if p['noise_amount'] > 0:
            noise = h.noise(arr.shape[0], arr.shape[1],
                            lo=-p['noise_amount'] * 60,
                            hi=p['noise_amount'] * 60,
                            seed=p['seed'])
            result = result + noise

        # Horizontal glitch bands
        n_bands = p['band_count']
        if n_bands > 0:
            rng = np.random.default_rng(p['seed'] + 1)
            h_img = arr.shape[0]
            for _ in range(n_bands):
                y = rng.integers(0, h_img)
                band_h = rng.integers(1, 4)
                shift = rng.integers(-12, 12)
                y2 = min(y + band_h, h_img)
                result[y:y2] = np.roll(result[y:y2], shift, axis=1)

        return h.clamp(result)
""").strip()


BUILTIN_SHADERS["Infrared"] = textwrap.dedent("""
    # @param float ir_strength  0.0  1.0  0.8   "Infrared effect strength"
    # @param float hue_shift   -180  180  130   "Hue rotation (degrees)"
    # @param float glow_radius  1.0  10.0 3.0   "Leaf glow radius"

    def process(arr, p, h):
        '''
        Simulates false-color infrared photography.
        In real IR film, vegetation (high near-IR reflectance) appears
        bright cyan/white while skies go dark. We approximate this by
        boosting greens, rotating hue, and adding a bloom on bright areas.
        '''
        # Boost green channel (proxy for IR-reflective areas like foliage)
        boosted = arr.copy()
        boosted[:, :, 1] = np.clip(arr[:, :, 1] * 1.8, 0, 255)

        # Rotate hue to shift palette to IR-characteristic tones
        rotated = h.hsl_shift(boosted, hue=p['hue_shift'], saturation=1.3)

        # Bright-area glow (blooming effect of IR-sensitive film)
        bright = np.clip(rotated - 160, 0, 255)
        glow = h.blur(bright, sigma=p['glow_radius'])
        result = h.blend_screen(rotated, glow, opacity=p['ir_strength'])

        return h.clamp(result)
""").strip()


BUILTIN_SHADERS["Halftone"] = textwrap.dedent("""
    # @param int   dot_size   2  20  6    "Halftone dot grid size (px)"
    # @param float contrast   0.5 3.0 1.5 "Contrast boost"
    # @param color ink_color  (20, 10, 15)  "Ink color"
    # @param color paper_color (245, 235, 210) "Paper/background color"

    def process(arr, p, h):
        '''
        Newspaper-style halftone dot pattern.
        Converts the image to grayscale, then replaces each grid cell
        with a dot whose size is proportional to the local brightness.
        Classic print reproduction artifact — very readable as a retro FX.
        '''
        gray = h.grayscale(arr)[:, :, 0]  # luminance
        gray = np.clip((gray - 128) * p['contrast'] + 128, 0, 255)

        H, W = gray.shape
        ds = max(2, p['dot_size'])

        ink    = np.array(p['ink_color'],   dtype=np.float32)
        paper  = np.array(p['paper_color'], dtype=np.float32)
        result = np.full((H, W, 3), paper, dtype=np.float32)

        for y in range(0, H, ds):
            for x in range(0, W, ds):
                # Average brightness in this cell
                cell = gray[y:y+ds, x:x+ds]
                avg  = cell.mean() / 255.0   # 0 = black, 1 = white

                # Dot radius proportional to DARKNESS (ink on paper)
                dot_radius = (1.0 - avg) * (ds / 2.0) * 0.95
                if dot_radius < 0.5:
                    continue

                cx = x + ds // 2
                cy = y + ds // 2

                # Rasterize circle
                for dy in range(-ds, ds + 1):
                    for dx in range(-ds, ds + 1):
                        if dx*dx + dy*dy <= dot_radius**2:
                            py, px = cy + dy, cx + dx
                            if 0 <= py < H and 0 <= px < W:
                                result[py, px] = ink

        return h.clamp(result)
""").strip()


BUILTIN_SHADERS["Pixel Sorting"] = textwrap.dedent("""
    # @param float threshold  0.0  1.0  0.4   "Sort trigger brightness"
    # @param select direction horiz,vert  horiz  "Sort direction"
    # @param float  sort_length 0.1 1.0 0.6   "Max sort run length"

    def process(arr, p, h):
        '''
        Glitch art pixel sorting — a popular datamoshing effect.
        Pixels above a brightness threshold are sorted by luminance
        in horizontal or vertical runs, creating streaking color artifacts.
        Inspired by the work of Kim Asendorf (sorted) and similar tools.
        '''
        result = arr.copy()
        H, W   = arr.shape[:2]
        thresh = p['threshold'] * 255.0
        vertical = p['direction'] == 'vert'
        max_run  = p['sort_length']

        lum = 0.2126*arr[:,:,0] + 0.7152*arr[:,:,1] + 0.0722*arr[:,:,2]

        if not vertical:
            for y in range(H):
                x = 0
                while x < W:
                    # Find start of a bright run
                    if lum[y, x] > thresh:
                        start = x
                        max_end = min(W, start + int(W * max_run))
                        end = start
                        while end < max_end and lum[y, end] > thresh:
                            end += 1
                        if end > start + 1:
                            segment = result[y, start:end]
                            keys    = lum[y, start:end]
                            order   = np.argsort(keys)
                            result[y, start:end] = segment[order]
                        x = end
                    else:
                        x += 1
        else:
            for x in range(W):
                y = 0
                while y < H:
                    if lum[y, x] > thresh:
                        start   = y
                        max_end = min(H, start + int(H * max_run))
                        end     = start
                        while end < max_end and lum[end, x] > thresh:
                            end += 1
                        if end > start + 1:
                            segment = result[start:end, x]
                            keys    = lum[start:end, x]
                            order   = np.argsort(keys)
                            result[start:end, x] = segment[order]
                        y = end
                    else:
                        y += 1

        return h.clamp(result)
""").strip()


BUILTIN_SHADERS["Dusk Grading"] = textwrap.dedent("""
    # @param float warmth     -1.0  1.0  0.3   "Warmth (+warm / -cool)"
    # @param float crush       0.0  0.4  0.15  "Shadow crush"
    # @param float highlights  0.0  1.0  0.2   "Highlight roll-off"
    # @param float saturation  0.5  2.0  1.3   "Saturation"
    # @param color shadow_tint (30, 10, 60)    "Shadow color tint"
    # @param color highlight_tint (255, 200, 140) "Highlight tint"

    def process(arr, p, h):
        '''
        Cinematic sunset/dusk color grading.
        Pushes shadows toward cool purple and highlights toward warm amber,
        mimicking the look of golden-hour anime scenes and lo-fi cover art.
        '''
        result = arr / 255.0  # work in [0,1]

        # Saturation
        lum = 0.2126*result[:,:,0] + 0.7152*result[:,:,1] + 0.0722*result[:,:,2]
        result = lum[:,:,np.newaxis] + p['saturation'] * (result - lum[:,:,np.newaxis])

        # Warmth: boost R/reduce B or vice versa
        w = p['warmth']
        result[:,:,0] = np.clip(result[:,:,0] + w * 0.15, 0, 1)
        result[:,:,2] = np.clip(result[:,:,2] - w * 0.10, 0, 1)

        # Shadow crush (lift blacks toward tint)
        shadow_w = np.clip(1.0 - result * 4, 0, 1)
        stint    = np.array(p['shadow_tint']) / 255.0
        result   = result + shadow_w * stint * p['crush']

        # Highlight roll-off (push highlights toward tint)
        hi_w  = np.clip((result - 0.75) * 4, 0, 1)
        htint = np.array(p['highlight_tint']) / 255.0
        result = result * (1 - hi_w * p['highlights']) + htint * hi_w * p['highlights']

        return h.clamp(np.clip(result, 0, 1) * 255.0)
""").strip()


BUILTIN_SHADERS["FujiColor 400"] = textwrap.dedent("""
    # @param select simulation fujicolor_400,pro_neg_hi,classic_chrome fujicolor_400 "Film simulation"
    # @param float strength     0.0  1.0  1.0   "Film look strength"
    # @param float warmth      -1.0  1.0  0.0   "Warmth (+warm / -cool)"
    # @param float tint        -1.0  1.0  0.0   "Tint (+magenta / -green)"
    # @param float highlights  -1.0  1.0  0.0   "Highlights (+brighter / -darker)"
    # @param float shadows     -1.0  1.0  0.0   "Shadows (+lift / -deepen)"
    # @param float halation     0.0  1.0  0.15  "Halation (red highlight glow)"
    # @param float chromatic_aberration 0.0 6.0 0.0 "Chromatic aberration (px at edge)"
    # @param float grain        0.0  1.0  0.2   "Film grain"
    # @param int   seed         0    999  42    "Grain seed"

    # mix    : RGB crosstalk. Every row sums to 1, so grays stay gray.
    # sat    : saturation multiplier
    # curve  : S-curve amount (0 = linear, 1 = full smoothstep)
    # shadow / highlight : RGB offsets added to dark / bright areas
    FILMS = {
        # Consumer negative: lively greens, green-cyan shadows, creamy highlights
        'fujicolor_400': {
            'mix': [[1.04, -0.02, -0.02], [0.00, 1.04, -0.04], [-0.02, 0.06, 0.96]],
            'sat': 1.10, 'curve': 0.25,
            'shadow': (-0.012, 0.016, 0.012), 'highlight': (0.020, 0.010, -0.020),
        },
        # Portrait: near-neutral color, soft saturation, crisp contrast
        'pro_neg_hi': {
            'mix': [[0.96, 0.04, 0.00], [0.02, 0.97, 0.01], [0.00, 0.04, 0.96]],
            'sat': 0.90, 'curve': 0.35,
            'shadow': (0.000, 0.000, 0.004), 'highlight': (0.008, 0.002, -0.004),
        },
        # Documentary: muted color, blues lean cyan, hard shadows
        'classic_chrome': {
            'mix': [[0.94, 0.06, 0.00], [0.03, 0.89, 0.08], [0.02, 0.10, 0.88]],
            'sat': 0.72, 'curve': 0.50,
            'shadow': (-0.006, 0.004, 0.008), 'highlight': (0.010, 0.004, -0.012),
        },
    }

    def luminance(img):
        return (0.2126 * img[:, :, 0:1]
              + 0.7152 * img[:, :, 1:2]
              + 0.0722 * img[:, :, 2:3])

    def scale_channel(ch, factor):
        # Bilinear zoom around the center; edges clamp instead of wrapping
        for axis in (0, 1):
            n = ch.shape[axis]
            c = (n - 1) / 2.0
            pos = np.clip((np.arange(n) - c) / factor + c, 0, n - 1)
            lo = np.floor(pos).astype(int)
            hi = np.minimum(lo + 1, n - 1)
            t = (pos - lo).reshape((-1, 1) if axis == 0 else (1, -1))
            ch = np.take(ch, lo, axis=axis) * (1 - t) + np.take(ch, hi, axis=axis) * t
        return ch

    def process(arr, p, h):
        '''
        jujur idk what to type in this documentation karena kek yaudah ini shader mimic
        warna roll film FujiColor400 anjazzz

        Also does Pro Neg. Hi and Classic Chrome via the simulation dropdown.
        These are hand-tuned approximations, not Fujifilm's official LUTs.
        Order follows a real camera: lens, film color, exposure, halation, grain.
        '''
        film = FILMS[p['simulation']]
        H, W = arr.shape[:2]
        result = arr / 255.0  # work in [0,1]

        # Lens: red is magnified and blue shrunk, so fringes grow toward the edges
        ca = p['chromatic_aberration']
        if ca > 0:
            k = ca / max(1.0, max(H, W) / 2.0)
            result[:, :, 0] = scale_channel(result[:, :, 0], 1.0 + k)
            result[:, :, 2] = scale_channel(result[:, :, 2], 1.0 / (1.0 + k))

        # Film color: crosstalk, saturation, S-curve, split toning
        look = result @ np.array(film['mix'], dtype=np.float32).T
        lum = luminance(look)
        look = np.clip(lum + film['sat'] * (look - lum), 0, 1)
        look = h.mix(look, look * look * (3.0 - 2.0 * look), film['curve'])
        lum = luminance(look)
        look = (look
                + (1.0 - lum) ** 2 * np.array(film['shadow'], dtype=np.float32)
                + lum ** 2 * np.array(film['highlight'], dtype=np.float32))
        result = h.mix(result, look, p['strength'])

        # White balance
        w, m = p['warmth'], p['tint']
        result = result * np.array([1 + 0.12 * w + 0.04 * m,
                                    1 - 0.08 * m,
                                    1 - 0.12 * w + 0.04 * m], dtype=np.float32)
        result = np.clip(result, 0, 1)

        # Tone: both terms are zero at pure black and white, so nothing clips
        result = (result
                  + 0.9 * p['shadows'] * result * (1 - result) ** 2
                  + 0.9 * p['highlights'] * result ** 2 * (1 - result))

        # Halation: light bouncing off the film base, glowing red-orange
        if p['halation'] > 0:
            bright = np.clip((luminance(result) - 0.7) / 0.3, 0, 1)
            glow = h.blur(np.repeat(bright, 3, axis=2).astype(np.float32),
                          sigma=max(1.0, min(H, W) * 0.012))
            glow = glow * np.array([1.0, 0.35, 0.12], dtype=np.float32) * p['halation']
            result = 1.0 - (1.0 - result) * (1.0 - glow)

        # Grain: same noise on all channels, strongest in the midtones
        if p['grain'] > 0:
            noise = h.noise(H, W, lo=-1, hi=1, seed=p['seed'])[:, :, 0:1]
            lum = np.clip(luminance(result), 0, 1)
            result = result + noise * p['grain'] * 0.15 * (0.25 + 3.0 * lum * (1 - lum))

        return h.clamp(result * 255.0)
""").strip()
