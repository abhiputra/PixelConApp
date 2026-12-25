"""
core/vn_dialog.py
-----------------
Visual Novel dialog box system — composited onto the image as a rendering layer.

This is NOT a UI component: it's a pure image processing function that
takes a PIL Image + config dict and returns a new PIL Image with the
dialog box drawn on top. The UI side (VNDialogEditor) calls this for preview
and export.

Think of it like the subtitle renderer in a media player — it operates
at the image level, not the widget level, so the output is what gets exported.

Config dict keys:
    text (str):            Dialog text content
    name (str):            Character name (empty = no name box)
    position (str):        "top" | "middle" | "bottom"
    opacity (float):       Box background opacity (0–1)
    border_style (str):    "pixel" | "rounded" | "none"
    border_color (tuple):  (R, G, B)
    text_color (tuple):    (R, G, B)
    name_color (tuple):    (R, G, B)
    box_color (tuple):     (R, G, B) — box fill color
    font_size (int):       Approximate font size (8–24)
    margin (int):          Outer margin in pixels
    padding (int):         Inner text padding in pixels
    portrait_img (Image | None): Character portrait image
    arrow (bool):          Small "next" triangle in the corner (blinks in ANIMATE)
    typewriter (bool):     ANIMATE only: text appears letter by letter
    typing_speed (int):    Letters per second
"""

import math

from PIL import Image, ImageDraw, ImageFont
import os

# Default VN config
DEFAULT_VN_CONFIG = {
    "text": "...",
    "name": "",
    "position": "bottom",
    "opacity": 0.82,
    "border_style": "pixel",
    "border_color": (0, 180, 220),
    "text_color": (220, 220, 240),
    "name_color": (0, 229, 255),
    "box_color": (8, 8, 22),
    "font_size": 14,
    "margin": 16,
    "padding": 14,
    "portrait_img": None,
    "arrow": False,
    "typewriter": False,
    "typing_speed": 20,
}

MAX_TYPING_SECONDS = 15   # longer texts are typed faster, to keep files small
HOLD_SECONDS = 2          # at least this long to read the finished text
BLINK_SECONDS = 0.8


def _get_font(size: int):
    """Try to load a font, fall back to default."""
    try:
        # Try to find a bundled or system monospace font
        for path in [
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
            "C:/Windows/Fonts/cour.ttf",
            "/System/Library/Fonts/Courier New.ttf",
        ]:
            if os.path.exists(path):
                return ImageFont.truetype(path, size)
    except Exception:
        pass
    return ImageFont.load_default()


def _first_letters(line: str, count: int) -> tuple[str, int]:
    """(start of the line with `count` letters, how many are left for the next line)"""
    for end, char in enumerate(line):
        if not char.isspace():
            if count == 0:
                return line[:end], 0
            count -= 1
    return line, count


def _wrap_text(text: str, font, max_width: int, draw: ImageDraw.Draw) -> list[str]:
    """Wrap text to fit within max_width pixels."""
    words = text.split()
    lines = []
    current_line = []

    for word in words:
        test_line = " ".join(current_line + [word])
        bbox = draw.textbbox((0, 0), test_line, font=font)
        if bbox[2] - bbox[0] <= max_width or not current_line:
            current_line.append(word)
        else:
            lines.append(" ".join(current_line))
            current_line = [word]

    if current_line:
        lines.append(" ".join(current_line))

    return lines


def render_vn_dialog(image: Image.Image, config: dict) -> Image.Image:
    """
    Render a VN-style dialog box onto the image.
    Returns a new PIL Image (does not modify in place).
    """
    overlay = render_vn_overlay(image.size, config)
    return Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")


def _letters(text: str) -> int:
    """Letters to type. Spaces are free, so line breaks don't change the count."""
    return len("".join(text.split()))


def animate_vn(config: dict, fps: float, loop_frames: int, still_width: int):
    """
    The dialog box over time, for pixelmotion.Animation.

    Returns (repeats, overlay). Typing usually takes longer than one motion
    loop, so the motion plays `repeats` whole times per dialog: both start
    over at the same moment and the result still loops without a jump.
    """
    cfg = {**DEFAULT_VN_CONFIG, **config}
    letters = _letters(cfg["text"])
    typing = 0
    repeats = 1
    if cfg["typewriter"] and letters:
        seconds = min(letters / cfg["typing_speed"], MAX_TYPING_SECONDS)
        typing = math.ceil(seconds * fps)
        repeats = math.ceil((typing + HOLD_SECONDS * fps) / loop_frames)
    hold = loop_frames * repeats - typing
    blinks = max(1, round(hold / fps / BLINK_SECONDS))

    def state(i: int) -> tuple[int, bool]:
        """(letters shown, arrow shown) in frame i."""
        if i < typing:
            return i * letters // typing, False
        return letters, cfg["arrow"] and (i - typing) * blinks / hold % 1 < 0.5

    def overlay(size: tuple[int, int]):
        last = None

        def draw(i: int) -> Image.Image:
            nonlocal last
            now = state(i % (loop_frames * repeats))
            if last is None or last[0] != now:
                shown, arrow = now
                last = now, render_vn_overlay(
                    size, {**cfg, "arrow": arrow}, size[0] / still_width, shown
                )
            return last[1]   # same object as long as nothing changes

        return draw

    return repeats, overlay


def render_vn_overlay(
    size: tuple[int, int], config: dict, scale: float = 1.0, letters: "int | None" = None
) -> Image.Image:
    """
    Just the dialog box, on a transparent RGBA image of `size`.

    `scale` enlarges everything in the box (text, margins, borders). The
    animation uses it to get the same layout as the still picture at another
    output size, with text drawn sharp instead of resized. `letters` shows only
    the first so many letters; the box keeps the size of the full text.
    """
    cfg = {**DEFAULT_VN_CONFIG, **config}
    w, h = size

    def px(value) -> int:
        return max(1, round(value * scale)) if value else 0

    margin = px(cfg["margin"])
    padding = px(cfg["padding"])
    box_color = tuple(cfg["box_color"])
    border_color = tuple(cfg["border_color"])
    text_color = tuple(cfg["text_color"])
    name_color = tuple(cfg["name_color"])
    opacity = int(cfg["opacity"] * 255)
    font_size = cfg["font_size"]
    border_style = cfg["border_style"]

    font = _get_font(px(font_size))
    name_font = _get_font(px(max(font_size - 2, 8)))

    # ── Portrait handling ────────────────────────────────────────────────
    portrait = cfg.get("portrait_img")
    portrait_w = 0
    if portrait is not None:
        portrait_h_target = px(90)
        portrait_ratio = portrait.width / portrait.height
        portrait_w = int(portrait_h_target * portrait_ratio)

    # ── Calculate box dimensions ─────────────────────────────────────────
    box_x = margin
    box_y_bottom = h - margin
    box_w = w - margin * 2
    text_area_w = box_w - padding * 2 - portrait_w - (px(8) if portrait_w else 0)

    # Temp draw for text measurement
    tmp = Image.new("RGBA", (1, 1))
    tmp_draw = ImageDraw.Draw(tmp)

    # Measured at scale 1, so the line breaks are the same at every scale
    base_font = _get_font(font_size)
    wrapped_lines = _wrap_text(cfg["text"], base_font, text_area_w / scale, tmp_draw)

    # Glyph widths are rounded to whole pixels, so text doesn't grow exactly
    # with `scale`. Use a slightly smaller font if a line would stick out.
    def widest(f) -> float:
        return max((tmp_draw.textlength(line, font=f) for line in wrapped_lines), default=0)

    if scale != 1:
        limit = max(text_area_w, widest(base_font) * scale)   # a too long word stays too long
        size_px = px(font_size)
        while size_px > 1 and widest(font) > limit:
            size_px -= 1
            font = _get_font(size_px)
    line_h = px(font_size + 4)
    text_block_h = len(wrapped_lines) * line_h

    name_h = px(font_size + 8) if cfg["name"] else 0
    box_h = text_block_h + padding * 2 + name_h
    box_h = max(box_h, px(60))

    # Position
    pos = cfg["position"]
    if pos == "bottom":
        box_y = h - margin - box_h
    elif pos == "top":
        box_y = margin
    else:  # middle
        box_y = (h - box_h) // 2

    # ── Draw dialog box onto overlay ─────────────────────────────────────
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Box fill
    draw.rectangle(
        [box_x, box_y, box_x + box_w, box_y + box_h],
        fill=(*box_color, opacity),
    )

    # Border
    if border_style == "pixel":
        # Hard pixel border (2px), inner half fainter
        border_w = px(2)
        for thickness in range(border_w):
            draw.rectangle(
                [box_x + thickness, box_y + thickness,
                 box_x + box_w - thickness, box_y + box_h - thickness],
                outline=(*border_color, 200 - thickness * 2 // border_w * 60),
            )
        # Pixel corner decorations (4 corners)
        corner_size = px(4)
        for cx, cy in [
            (box_x, box_y), (box_x + box_w - corner_size, box_y),
            (box_x, box_y + box_h - corner_size),
            (box_x + box_w - corner_size, box_y + box_h - corner_size),
        ]:
            draw.rectangle([cx, cy, cx + corner_size, cy + corner_size],
                           fill=(*border_color, 255))

    elif border_style == "rounded":
        draw.rounded_rectangle(
            [box_x, box_y, box_x + box_w, box_y + box_h],
            radius=px(6), outline=(*border_color, 200), width=px(2),
        )

    # Name box (above main box)
    if cfg["name"]:
        name_bbox = tmp_draw.textbbox((0, 0), cfg["name"], font=name_font)
        name_w = name_bbox[2] - name_bbox[0] + padding * 2
        name_box_h = name_h
        name_box_y = box_y - name_box_h + px(2)

        draw.rectangle(
            [box_x + px(8), name_box_y, box_x + px(8) + name_w, name_box_y + name_box_h],
            fill=(*box_color, min(255, opacity + 20)),
        )
        if border_style != "none":
            draw.rectangle(
                [box_x + px(8), name_box_y, box_x + px(8) + name_w, name_box_y + name_box_h],
                outline=(*border_color, 180), width=px(1),
            )
        draw.text(
            (box_x + px(8) + padding, name_box_y + px(4)),
            cfg["name"], font=name_font, fill=(*name_color, 255)
        )

    # Portrait
    text_x_start = box_x + padding
    if portrait is not None:
        portrait_resized = portrait.resize(
            (portrait_w, portrait_h_target), Image.Resampling.NEAREST
        ).convert("RGBA")
        portrait_y = box_y + (box_h - portrait_h_target) // 2
        overlay.paste(portrait_resized, (box_x + padding, portrait_y), portrait_resized)
        text_x_start = box_x + padding + portrait_w + px(8)

    # Text
    text_y = box_y + padding + name_h
    for line in wrapped_lines:
        if letters is not None:
            line, letters = _first_letters(line, letters)
        draw.text((text_x_start, text_y), line, font=font, fill=(*text_color, 240))
        text_y += line_h

    # "Next" triangle: rows of 7, 5, 3, 1 blocks, inside the bottom padding
    if cfg["arrow"]:
        block = px(2)
        left = box_x + box_w - padding - 7 * block
        top = box_y + box_h - px(4) - 4 * block
        for row in range(4):
            draw.rectangle(
                [left + row * block, top + row * block,
                 left + (7 - row) * block - 1, top + (row + 1) * block - 1],
                fill=(*text_color, 255),
            )

    return overlay
