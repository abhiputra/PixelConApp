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
"""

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
}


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
    cfg = {**DEFAULT_VN_CONFIG, **config}

    # Work on RGBA for compositing
    result = image.convert("RGBA")
    w, h = result.size

    margin = cfg["margin"]
    padding = cfg["padding"]
    box_color = tuple(cfg["box_color"])
    border_color = tuple(cfg["border_color"])
    text_color = tuple(cfg["text_color"])
    name_color = tuple(cfg["name_color"])
    opacity = int(cfg["opacity"] * 255)
    font_size = cfg["font_size"]
    border_style = cfg["border_style"]

    font = _get_font(font_size)
    name_font = _get_font(max(font_size - 2, 8))

    # ── Portrait handling ────────────────────────────────────────────────
    portrait = cfg.get("portrait_img")
    portrait_w = 0
    if portrait is not None:
        portrait_h_target = 90
        portrait_ratio = portrait.width / portrait.height
        portrait_w = int(portrait_h_target * portrait_ratio)

    # ── Calculate box dimensions ─────────────────────────────────────────
    box_x = margin
    box_y_bottom = h - margin
    box_w = w - margin * 2
    text_area_w = box_w - padding * 2 - portrait_w - (8 if portrait_w else 0)

    # Temp draw for text measurement
    tmp = Image.new("RGBA", (1, 1))
    tmp_draw = ImageDraw.Draw(tmp)

    wrapped_lines = _wrap_text(cfg["text"], font, text_area_w, tmp_draw)
    line_h = font_size + 4
    text_block_h = len(wrapped_lines) * line_h

    name_h = (font_size + 8) if cfg["name"] else 0
    box_h = text_block_h + padding * 2 + name_h
    box_h = max(box_h, 60)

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
        # Hard pixel border (2px)
        for thickness in range(2):
            draw.rectangle(
                [box_x + thickness, box_y + thickness,
                 box_x + box_w - thickness, box_y + box_h - thickness],
                outline=(*border_color, 200 - thickness * 60),
            )
        # Pixel corner decorations (4 corners)
        corner_size = 4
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
            radius=6, outline=(*border_color, 200), width=2,
        )

    # Name box (above main box)
    if cfg["name"]:
        name_bbox = tmp_draw.textbbox((0, 0), cfg["name"], font=name_font)
        name_w = name_bbox[2] - name_bbox[0] + padding * 2
        name_box_h = name_h
        name_box_y = box_y - name_box_h + 2

        draw.rectangle(
            [box_x + 8, name_box_y, box_x + 8 + name_w, name_box_y + name_box_h],
            fill=(*box_color, min(255, opacity + 20)),
        )
        if border_style != "none":
            draw.rectangle(
                [box_x + 8, name_box_y, box_x + 8 + name_w, name_box_y + name_box_h],
                outline=(*border_color, 180),
            )
        draw.text(
            (box_x + 8 + padding, name_box_y + 4),
            cfg["name"], font=name_font, fill=(*name_color, 255)
        )

    # Portrait
    text_x_start = box_x + padding
    if portrait is not None:
        portrait_resized = portrait.resize(
            (portrait_w, 90), Image.Resampling.NEAREST
        ).convert("RGBA")
        portrait_y = box_y + (box_h - 90) // 2
        overlay.paste(portrait_resized, (box_x + padding, portrait_y), portrait_resized)
        text_x_start = box_x + padding + portrait_w + 8

    # Text
    text_y = box_y + padding + name_h
    for line in wrapped_lines:
        draw.text((text_x_start, text_y), line, font=font, fill=(*text_color, 240))
        text_y += line_h

    # Composite overlay onto result
    result = Image.alpha_composite(result, overlay)
    return result.convert("RGB")
