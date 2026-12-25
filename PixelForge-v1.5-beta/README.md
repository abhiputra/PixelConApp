# PixelForge
### Turning your anime artwork to an 8-bit pixelated art :D

A native desktop image processing tool for converting photos and artwork into stylized pixel art with retro anime and Y2K-futurist aesthetics.

---

## Changelog

### v1.5 beta — Real pixel art, one FX engine for STILL and ANIMATE

Background, measurements and sources: [docs/reverse-engineering-v1.5.md](docs/reverse-engineering-v1.5.md) (Indonesian).

**Pixel engine**
- Everything up to dithering now runs on the block grid, one pixel per block, and is enlarged afterwards. Before, dithering ran on the enlarged picture and broke the blocks.
- Dithering sees the original colors. Before, the picture was snapped to the palette first, so Floyd–Steinberg changed nothing at all.
- New **Sampling**: Edge-Aware (default), Crisp, or Average (the v1.3 look). New **Line Weight**, **Adjust** (brightness, contrast, saturation before the palette) and **Clean Stray Blocks**.
- **K-Means** is a real k-means now, and the default. It used to fall back to Median Cut silently.
- Seven more palettes: Commodore 64, EGA, Sweetie 16, Virtual Boy, Mono, Old Photo, Print (CMYK). The old ones are unchanged.
- **AUTO** picks a Block Size for about 200 blocks. **SAVE 1:1 GRID** (`Ctrl+Shift+G`) exports one pixel per block.

**FX**
- STILL and ANIMATE share one FX engine. Every effect and the shader work in loops, and the first frame is identical to the still picture (with Ghosting and TV Echo off).
- The seven existing effects give byte-for-byte the same still result as v1.3 on the same input (tested against a frozen copy).
- New: **VHS Tape**, **Palette Cycle**, **Dither Fade**. New slider **FX Motion** (0 = effects stand still).
- Shaders can read `h.t`, the position in the loop (0 to 1).
- Halftone and Pixel Sorting no longer loop over pixels in Python. Halftone also crashed with recent numpy versions; fixed.

**Preview**
- Blocks are drawn with a whole number of screen pixels where that fits, so they are all equally large.
- Zoom and pan stay when a setting changes.

**What behaves differently**
- New defaults: Edge-Aware, K-Means, Bayer 2×2 at 0.20. For the old look: Average, Median Cut, dither None.
- Dither intensity runs from 0 to 1 (was 0.1 to 2) and also works for Floyd–Steinberg.
- The result is a whole number of blocks, so it can be up to one block smaller than the source.
- The Glitch and CRT sliders of the animation tab are gone; use RGB Glitch, CRT Scanlines and Vignette in the FX tab. The `pixelmotion` command line still has them.
- The first run on a new picture takes longer than in v1.3 (Edge-Aware does more work). FX changes after that are faster.

---

### v1.3 — Animation Editor (looping GIF / MP4)

**What changed:**
- New **ANIMATE mode** in the main window (`STILL | ANIMATE` above the preview, or `Ctrl+Shift+A`): turns the picture into a short seamless loop with bob, ghosting, TV echo, glitch and CRT, exported as GIF or MP4.
- The character can be separated from the background by hand (wand / brush / box) or by loading a transparent PNG. No AI.
- Fixed a crash (`IndexError` in `quantize_palette`) on images with fewer colors than the palette size, e.g. existing pixel art.
- New dependency: `imageio-ffmpeg` (ships its own ffmpeg). Run `pip install -r requirements.txt` again.

**Good to know:**
- The loop is rendered from the source on the block grid, so dither dots are one full block. The still RESULT dithers at full resolution, so it looks finer.
- In ANIMATE the right panel has two tabs: PIXEL (the usual settings) and ANIMATION. `EXPORT` saves a GIF or MP4 there, and an image in STILL.
- The VN dialog sits still on top of the loop, above glitch and CRT. It shows while the loop plays and in the GIF / MP4.
- The VN editor has a blinking ▼ and typewriter text. While typing, the motion loop repeats until the text is done plus 2 s to read it. Texts that need over 15 s are typed faster.
- The FX sliders are not part of the animation. Palette, dither, color grade and shader are.
- GIF holds 256 colors. CRT + glitch usually go over that and get rounded; MP4 keeps them all.

---

### v1.2 — New builtin shader: Warm Glow

**What changed:**
Added **"Warm Glow"** to the builtin shader library (`core/shader_engine.py`, `BUILTIN_SHADERS` dict) — a warm-amber counterpart to the existing "Neon Glow" shader. Appears automatically in the Shader Editor's built-in dropdown; no other files needed changes, since that dropdown is populated dynamically from the `BUILTIN_SHADERS` dict rather than a hardcoded list.

**Why a shader instead of a palette preset:**
The original ask was for a "warm color palette." A static palette preset can only *quantize* colors — it has no concept of brightness or spatial spread, so it can't make anything glow. A glow is inherently a post-process operation (isolate bright pixels → blur → tint → blend), which is exactly what the shader engine is built for and what "Neon Glow" already does — just tuned electric-cyan instead of warm-amber. So this shipped as a shader, not a palette entry.

**How it differs from just recoloring Neon Glow's tint:**
Two stacked passes, not one:
1. A **global warmth push** (nudges every pixel toward red/orange, away from blue) — same technique as the existing "Dusk Grading" shader.
2. A **screen-space bloom** on bright regions only, tinted warm and blurred outward.

Skipping step 1 and only doing step 2 would just be Neon Glow with a different tint color. Step 1 is what makes the *whole image* read as warmer, not just the areas that happen to bloom — the difference between "cozy lamp light in a room" and "a cyan bloom effect that happens to be orange."

**Parameters:**

| Param | Range | Default | Effect |
|---|---|---|---|
| `intensity` | 0.1 – 2.0 | 0.9 | Overall glow strength |
| `radius` | 1.0 – 15.0 | 7.0 | Bloom blur spread (px) |
| `warmth` | 0.0 – 1.0 | 0.5 | Global R-up / B-down push |
| `threshold` | 0.3 – 0.9 | 0.55 | Brightness cutoff for what blooms |
| `tint` | — | (255, 150, 60) | Glow color, warm amber by default |

**How this was verified (not just "it runs without an error"):**
Every claim above was checked with actual pixel measurements against a synthetic test image, not visual inspection:
- Compiled through the real sandboxed `compile_shader()` path (the one the Shader Editor actually uses), not just `ast.parse`.
- Ran through `shader.run()` directly *and* through the full 8-stage `run_pipeline()` — confirms it works both standalone and wired into `PipelineConfig.shader_source` exactly as the UI triggers it.
- Measured a blue test region before/after: R increased (30→38), B decreased (220→213) — confirms the warmth push direction is actually correct, not just assumed from the code.
- Measured brightness just outside a bright test square vs. a far background patch: +12.4 units — confirms the bloom actually spreads spatially, it isn't a no-op.
- Measured R vs. B in the bloom halo specifically (124.7 vs 101.5) — confirms the halo itself is warm-toned, not an accidentally-cyan bloom with a mislabeled default color.
- Boundary tests: `warmth=0.0` produces exactly zero channel shift (30→30, 220→220); pure-black and pure-white inputs at max param values stay clamped inside `[0, 255]` with no overflow/underflow.

---

### v1.1 — Typography overhaul: Space Mono, size bump, weight hierarchy

**What changed:**
- Swapped the UI typeface from Jersey 10 (pixelated display font) to **Space Mono** (Regular + Bold), Google Fonts, OFL-licensed.
- Bumped the base UI font size from 11px → 13px, with every other explicit size in the stylesheet scaled up proportionally (roughly +2px across the board).
- Introduced deliberate **bold vs. regular weight hierarchy** instead of making every button/label bold by default. See the "Weight Hierarchy" table below.
- Widened several fixed-width containers that were sized for the old, smaller font and would otherwise clip text at the new sizes (see "The regression this caused" below).

**Why Space Mono over Jersey 10:**
Jersey 10 is a great *identity* font — chunky, pixelated, unmistakably retro — but at body-text sizes it sacrifices legibility for character. Space Mono keeps a technical, monospaced, terminal-like feel (still on-brand for a "creative workstation" aesthetic) while staying readable at the smaller sizes used throughout the controls panel, sliders, and dialogs. Bigger, clearer, still retro-coded — just retro-*computing* instead of retro-*handheld-console*.

**Weight hierarchy (the actual design fix):**

Before this version, nearly every clickable element in the stylesheet was bold — every button, regardless of importance. That's not hierarchy, that's just uniform loudness; if everything is emphasized, nothing is. The fix:

| Weight | Used for |
|---|---|
| **Bold** | Primary actions (Import, Export), section headers, live slider values, the *selected* tab state |
| Regular | Secondary/utility buttons (VN Dialog, Palette Editor, Shader Editor, Reset), body text, muted labels, inactive states |

This means bold now actually signals something — "this is the primary thing to click" or "this is live/current state" — instead of being cosmetic default styling applied everywhere uniformly.

**The regression this caused, and how it was caught:**

Bumping the base font size broke several fixed-width UI elements that were sized around the old, smaller font. This wasn't caught by eyeballing a screenshot — it was caught by actually measuring rendered text width with `QFontMetrics` against each container's real available space, then re-verified against Qt's own layout engine (`widget.width()` vs `widget.sizeHint()`) after the fix. Screenshots are misleading at small sizes and prone to compression artifacts; pixel measurements aren't.

Confirmed overflows and fixes:

| Element | File | Old | New | Why |
|---|---|---|---|---|
| Import panel width | `ui/main_window.py` | 200px | 250px | "IMPORT IMAGE" button text overflowed by 43px at the new bold 13px + letter-spacing |
| Subtitle letter-spacing | `ui/main_window.py` | 2px | 0.5px | "retro anime pixel engine" overflowed by 63px even after widening the panel |
| Info-table key column | `ui/main_window.py` | 48px | 82px | "Palette:" (the longest key) overflowed by 30px |
| Controls panel width | `ui/main_window.py` | 290px | 360px | Combo box content ("Generate (Auto)", "Floyd–Steinberg") needs ~188px of functional width alongside a wider label column — didn't fit in the old frame at the new 13px base font |
| Slider/row label column | `ui/panels/controls_panel.py` | 110px | 136px | "  └ Intensity" (used on 4 FX rows) was the true worst case at 127px — wider than "Export Scale," which is what a quick glance would've caught instead |
| Slider value readout | `ui/panels/controls_panel.py` | 38px | 46px | Two-decimal values like "0.60" overflowed by 4px |
| Reset button | `ui/panels/controls_panel.py` | 52px | 96px | Needed text(59px) + padding(32px) = 91px; first attempt at 76px still failed measurement by 15px |
| Custom palette label | `ui/panels/controls_panel.py` | — | `setWordWrap(True)` added | Was passing but only by 21px of margin — added wrapping as insurance rather than leaving a razor-thin, easily-broken assumption in place |

**What didn't need to change:** `core/vn_dialog.py` — the text renderer for VN dialog boxes baked into *exported images* — was intentionally left alone again. That's a separate PIL rendering path with its own word-wrap math, unrelated to the Qt UI font.

---

### v1.0 — Initial release
PySide6 desktop app: 8-stage image pipeline (pixelate → palette → dither → FX → color grade → shader → scale → export), custom shader scripting engine, visual palette editor, VN dialog compositor, Jersey 10 pixelated UI font.

---

## Features

| Module | What it does |
|---|---|
| **Pixel Engine** | One color per block: Edge-Aware, Crisp or Average sampling, line weight, stray cleanup |
| **Palette System** | Median Cut / Octree / K-Means quantization + 14 presets |
| **Dither Engine** | Floyd–Steinberg, Bayer 2×/4×/8×, Blue Noise, or none |
| **FX Chain** | CRT scanlines, bloom, RGB glitch, chromatic aberration, ghost trail, vignette, film grain, VHS tape, palette cycle, dither fade |
| **Shader Editor** | Write custom pixel shaders in Python/NumPy — live preview, auto-generated param UI |
| **Palette Editor** | Visual swatch editor, drag-to-reorder, import/export GPL · HEX · ASE |
| **VN Dialog System** | Composite visual novel textboxes onto the output image |
| **ANIMATE mode** | Seamless loops with a moving character and every FX of the still, saved as GIF or MP4 |
| **Export** | PNG · JPEG · BMP at 1× / 2× / 4× upscale, or one pixel per block |

---

## Setup

### Requirements

- Python 3.11+
- ~150 MB disk space (mostly OpenCV)

### Install

```bash
# Clone or extract the project
cd pixelforge

# Create a virtual environment (recommended)
python -m venv .venv

# Activate it
# Linux / macOS:
source .venv/bin/activate
# Windows:
.venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
```

### Run

```bash
python main.py
```

---

## Dependencies

```
PySide6>=6.5.0       — Qt6 UI framework
Pillow>=10.0.0       — core image I/O and quantization
numpy>=1.24.0        — vectorized pixel math
opencv-python>=4.8.0 — blur, remap, color space ops
scipy>=1.10.0        — KDTree for fast palette lookup
imageio-ffmpeg>=0.4.9 — bundled ffmpeg for MP4 export
```

---

## Typeface

The UI font is **Space Mono** (Regular + Bold) — a monospaced typeface
designed by Colophon Foundry (Benjamin Critton) for the 2016 Google Fonts
relaunch. Licensed under the SIL Open Font License 1.1. See the v1.1
changelog above for why this replaced the original Jersey 10 pixel font,
and the full list of layout fixes that came with the switch.

Both weight files are bundled at `assets/fonts/SpaceMono-Regular.ttf` and
`assets/fonts/SpaceMono-Bold.ttf`, registered with Qt at startup
(`_load_bundled_fonts()` in `main.py`) via
`QFontDatabase.addApplicationFont()` — no system-wide font installation
required. Both register under the same family name ("Space Mono"), so
`QFont.setBold(True)` / QSS `font-weight: bold` picks the real Bold cut
automatically instead of Qt synthetically thickening the Regular glyphs
(which looks noticeably worse on a monospace face). The license text is
included alongside them at `assets/fonts/OFL.txt`, as required for
redistribution.

If a font file is ever missing or fails to load, the app doesn't crash —
every QSS `font-family` rule lists "Courier New" (then "Lucida Console",
"Consolas", monospace) right after "Space Mono" as a fallback chain, so the
UI just degrades to system monospace instead of breaking.

**Note:** the VN Dialog text that gets baked *into exported images*
(`core/vn_dialog.py`) intentionally still uses system monospace fonts
(DejaVu / Liberation / Courier), not Space Mono — that's a separate PIL
text-rendering path used for in-image dialog boxes, distinct from the Qt
UI font, and changing it risks breaking the word-wrap width math there.

---

## Keyboard Shortcuts

| Key | Action |
|---|---|
| `Ctrl+O` | Import image |
| `Ctrl+S` | Export result |
| `Ctrl+Shift+G` | Export 1:1 grid (1 px = 1 block) |
| `F5` | Re-process now |
| `Ctrl+0` | Reset zoom / pan |
| `Ctrl+Shift+V` | VN Dialog Editor |
| `Ctrl+Shift+S` | Shader Script Editor |
| `Ctrl+Shift+P` | Palette Editor |
| `Ctrl+Shift+A` | Switch STILL / ANIMATE |
| `Ctrl+Enter` | Run shader (inside Shader Editor) |
| `F1` | Keyboard shortcut reference |

---

## Processing Pipeline

```
Import image
    │
    ▼
[1] Sample blocks    one color per block: Edge-Aware | Crisp | Average
    │                (+ Line Weight before, Adjust after)
    ▼
[2] Palette          generate (K-Means / Median Cut / Octree)
                     OR preset (Anime Retro, PICO-8, Gameboy, etc.)
                     OR custom (from Palette Editor)
    │
    ▼
[3] Dither           Floyd–Steinberg | Bayer 2/4/8× | Blue Noise | None
    │                → real pixel art, 1 px per block (SAVE 1:1 GRID)
    │                → ANIMATE moves the character here
    ▼
[4] FX Chain         palette cycle → dither fade → ENLARGE → VHS → scanlines
                     → bloom → glitch → chroma → ghost → vignette → grain
    │
    ▼
[5] Color Grade      saturation + contrast (optional, code only)
    │
    ▼
[6] Shader Script    custom Python/NumPy shader (optional)
    │
    ▼
[7] Export Scale     1× | 2× | 4× nearest-neighbor upscale
    │
    ▼
[8] Output           PNG / JPEG / BMP
                     + optional VN Dialog composite layer
```

---

## Shader Scripting

Write custom pixel effects in Python. The shader editor provides:
- Syntax-highlighted code editor (retro color scheme)
- Auto-generated parameter controls from `@param` annotations
- Live preview on a background thread
- Built-in shader library (7 presets)
- Save / load `.py` shader files

### Shader anatomy

```python
# @param float intensity  0.0  1.0  0.5   "Effect strength"
# @param int   radius     1    15   6     "Blur radius"
# @param color tint       (0, 200, 255)   "Tint color"
# @param bool  invert     False           "Invert output"
# @param select blend     add,screen,mul  add  "Blend mode"

def process(arr, p, h):
    """
    arr : np.float32 (H, W, 3)  — pixel data in [0, 255]
    p   : dict                  — your @param values by name
    h   : ShaderHelpers         — utility functions
    returns: np.float32 (H, W, 3)
    """
    result = arr.copy()
    # ... your code ...
    return h.clamp(result)
```

### @param types

| Type | Syntax | Generates |
|---|---|---|
| `float` | `@param float name min max default "Label"` | Slider |
| `int` | `@param int name min max default "Label"` | Slider (integer steps) |
| `color` | `@param color name (R,G,B) "Label"` | Color picker button |
| `bool` | `@param bool name True\|False "Label"` | Checkbox |
| `select` | `@param select name opt1,opt2 default "Label"` | Dropdown |

### ShaderHelpers API (`h.`)

```python
h.clamp(arr, lo=0, hi=255)          # clip to range
h.normalize(arr)                    # remap to [0, 255]
h.blur(arr, sigma=2.0)              # Gaussian blur
h.sharpen(arr, amount=1.0)          # unsharp mask
h.grayscale(arr)                    # BT.709 luminance → 3ch
h.channel(arr, ch)                  # extract R/G/B channel (0/1/2)
h.shift(arr, dx=0, dy=0)            # roll/shift pixels
h.edge(arr)                         # Sobel edge magnitude
h.mix(a, b, t)                      # linear interpolation
h.blend_add(a, b, opacity=1.0)      # additive blend
h.blend_screen(a, b, opacity=1.0)   # screen blend mode
h.blend_multiply(a, b, opacity=1.0) # multiply blend mode
h.hsl_shift(arr, hue, saturation, lightness)
h.noise(h, w, lo, hi, seed)         # random noise array
h.tint(arr, color_tuple, strength)  # solid color blend
h.t                                 # position in the ANIMATE loop, 0..1 (0 in STILL)
```

### Built-in shaders

| Shader | What it does |
|---|---|
| **Neon Glow** | Saturation boost + screen-space bloom with tint |
| **Warm Glow** | Global warmth push + screen-space bloom, tuned amber (not electric-cyan) |
| **Anime Linework** | Sobel edge detection → colored cel outlines |
| **VHS Tape** | Chroma bleed + luma crush + horizontal glitch bands |
| **Infrared** | False-color IR simulation with hue rotation |
| **Halftone** | Newspaper-style dot pattern with ink/paper colors |
| **Pixel Sorting** | Glitch art pixel sorting by brightness threshold |
| **Dusk Grading** | Cinematic shadow/highlight color grading |
| **FujiColor 400** | Fujifilm-style film simulation: FujiColor 400, Pro Neg. Hi, Classic Chrome |

---

## Palette Editor

- Scrollable swatch grid (click to select, double-click to edit, drag to reorder)
- Right-click context menu: delete, duplicate, copy hex
- Sort by: hue, brightness, saturation, R, G, B
- Deduplicate: remove near-duplicate colors by Euclidean distance threshold
- **Extract from image**: auto-quantize current result → palette
- **Send to Pipeline**: inject custom palette into processing config

### Supported formats

| Format | Extension | Description |
|---|---|---|
| GIMP Palette | `.gpl` | Human-readable text, widely compatible |
| Hex list | `.hex` / `.txt` | One `#RRGGBB` per line |
| Adobe Swatches | `.ase` | Binary format, Photoshop/Illustrator compatible |

---

## VN Dialog System

Composites a visual novel-style dialog box onto the output image as a separate rendering layer. Settings:

- Character name (with separate name box)
- Dialog text (auto word-wrapped)
- Position: top / middle / bottom
- Box opacity, fill color, border color, text color
- Border styles: pixel (retro), rounded, none
- Font size
- Character portrait image (optional)

The dialog is composited at export time using Pillow's alpha compositing — it's not baked into the pixel processing, so you can toggle it off without re-running the pipeline.

---

## Project Structure

```
pixelforge/
├── main.py                     # Entry point (also loads the bundled font)
├── requirements.txt
│
├── assets/
│   └── fonts/
│       ├── SpaceMono-Regular.ttf # Bundled UI font, regular weight
│       ├── SpaceMono-Bold.ttf    # Bundled UI font, bold weight (real cut, not synthetic)
│       └── OFL.txt               # SIL Open Font License for Space Mono
│
├── core/                       # All image processing (UI-free)
│   ├── cells.py                # One color per block (edge-aware sampling)
│   ├── pixelate.py             # Grid size + plain average pixelation
│   ├── palette.py              # K-means / Median Cut / Octree + presets
│   ├── palette_io.py           # GPL/HEX/ASE import-export
│   ├── dither.py               # FS / Bayer / Blue Noise, on the block grid
│   ├── fx.py                   # 10 effects, for stills and loops
│   ├── shader_engine.py        # Shader DSL: parser, sandbox, helpers, builtins
│   ├── vn_dialog.py            # VN dialog PIL compositor
│   ├── animation.py            # Block grid → movement → FX per frame
│   └── pipeline.py             # The whole pipeline, shared by STILL and ANIMATE
│
├── pixelmotion/                # Loop engine: selection, effects, GIF/MP4 (UI-free)
├── tests/                      # python -m pytest
│
└── ui/                         # PySide6 UI layer
    ├── style.py                # Full QSS retro-futurist stylesheet
    ├── worker.py               # QThread for async pipeline execution
    ├── main_window.py          # Main window + coordinator
    ├── shader_editor.py        # Shader script editor dialog
    ├── palette_editor.py       # Visual palette editor dialog
    ├── dialog_overlay.py       # VN dialog editor dialog
    ├── animation_editor.py     # ANIMATE mode: canvas + controls
    └── panels/
        ├── controls_panel.py   # All processing knobs + sliders
        └── preview_panel.py    # Zoomable before/after canvas
```

---

## Known Limitations

- **Floyd–Steinberg in loops**: one changed block reshuffles all dots after it. Bayer or Blue Noise stay steady.
- **Shaders in ANIMATE** run on every frame at output size, so a slow shader makes a slow export. Sizes in a shader are output pixels and don't scale with the export.
- **GIF** holds 256 colors. Bloom, VHS and grain go far over that and get rounded; MP4 keeps them.
- **ASE export**: implements RGB entries only. CMYK/LAB colors in imported ASE files are skipped.
- **Shader sandbox**: uses Python `exec()` with a restricted namespace. Not 100% sandboxed — don't run untrusted shader files from the internet.
- Images > 2048px are automatically downsampled on import.

---

## Extending PixelForge

### Add a new FX effect

1. Write a function in `core/fx.py`: uint8 array in, uint8 array out, plus a `clock`. Use only the clock for movement, and return the still picture at frame 0.
2. Add its settings to `FXConfig`, one of them named `<effect>_enabled`. Sizes in pixels also belong in `FXConfig.at_scale()`.
3. Add it to the chain in `apply_fx()` (or `apply_grid_fx()` if it works on blocks).
4. Add UI controls in `ui/panels/controls_panel.py` → `_build_fx_section()`.
5. Add its name to `FULL_SIZE` or `ON_GRID` in `tests/test_fx.py`. That tests the loop for you.

### Add a new dithering mode

1. Ordered modes only need a tile of thresholds: add it to `_thresholds()` in `core/dither.py`. Anything else gets its own branch in `quantize_grid()`.
2. Add an entry to `DITHER_MODES` dict.
3. It automatically appears in the UI dropdown.

### Add a new palette preset

1. Add your color list to `PRESET_PALETTES` in `core/palette.py`. A ramp of one hue also goes into `TONE_PALETTES`.
2. It automatically appears in the preset dropdown and the quick-load buttons (add it to the ImportPanel list in `ui/main_window.py`).

### Add a new built-in shader

1. Write your shader string following the `process(arr, p, h)` contract.
2. Add it to `BUILTIN_SHADERS` dict in `core/shader_engine.py`.
3. It automatically appears in the Shader Editor's built-in library dropdown.

### Fujifilm Shader Implementatiom
1. Mimics the Fujifilm's color science, especially Pro Negative High, and Classic Chrome,
   available in the **FujiColor 400** built-in shader through its `simulation` dropdown.
2. To add another simulation, add an entry to `FILMS` in the shader source and its name to the `simulation` `@param` line.
3. The looks are hand-tuned approximations, not official Fujifilm LUTs.
