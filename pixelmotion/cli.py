"""Perintah terminal.

    python -m pixelmotion render gambar.png -o hasil.gif -o hasil.mp4 --crt 0.5
"""

from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path

from .export import CANVAS_PRESETS, save_gif, save_mp4
from .render import render_frames
from .scene import FPS_CHOICES, Scene, Settings, detect_pixel_size, load_rgba


def build_parser() -> argparse.ArgumentParser:
    defaults = Settings()
    parser = argparse.ArgumentParser(prog="pixelmotion", description="Animasi loop untuk pixel art.")
    commands = parser.add_subparsers(dest="command", required=True)

    render = commands.add_parser("render", help="render langsung ke GIF/MP4")
    render.add_argument("image", help="gambar, atau background kalau --character dipakai")
    render.add_argument("-o", "--output", action="append", required=True,
                        help=".gif atau .mp4, boleh dipakai berkali-kali")
    layer = render.add_mutually_exclusive_group()
    layer.add_argument("--character", help="PNG karakter dengan background transparan")
    layer.add_argument("--mask", help="gambar hitam-putih, putih = karakter")
    render.add_argument("--bob", type=int, default=defaults.bob, help="0-8 pixel")
    for name in ("ghosting", "echo", "glitch", "crt"):
        render.add_argument(f"--{name}", type=float, default=0.0, help="0 sampai 1")
    render.add_argument("--fps", type=float, default=defaults.fps, choices=FPS_CHOICES)
    render.add_argument("--frames", type=int, default=defaults.frames, help="panjang satu loop")
    render.add_argument("--seed", type=int, default=defaults.seed, help="variasi pola glitch")
    render.add_argument("--canvas", default="story", choices=[*CANVAS_PRESETS, "none"],
                        help="ukuran bingkai MP4")
    render.add_argument("--min-seconds", type=float, default=6.0, help="durasi minimal MP4")

    render.add_argument("--pixel-size", type=int,
                        help="gambar sudah diperbesar berapa kali (default: ditebak)")
    return parser


def run_render(args) -> None:
    outputs = [Path(p) for p in args.output]
    for path in outputs:
        if path.suffix.lower() not in (".gif", ".mp4"):
            raise ValueError(f"unsupported format: {path.name}. Use .gif or .mp4")

    sources = [args.image] + ([args.character] if args.character else [])
    pixel_size = args.pixel_size or detect_pixel_size(*sources)
    if args.character:
        scene = Scene.from_layers(args.image, args.character, pixel_size)
    else:
        mask = load_rgba(args.mask)[..., :3].mean(-1) > 127 if args.mask else None
        scene = Scene.from_image(args.image, mask, pixel_size)
    print(f"grid {scene.size[0]}x{scene.size[1]} (pixel size {pixel_size})")
    if scene.character is None and (args.bob or args.ghosting):
        print("note: bob and ghosting need --character or --mask")

    names = ("bob", "ghosting", "echo", "glitch", "crt", "fps", "frames", "seed")
    anim = render_frames(scene, Settings(**{name: getattr(args, name) for name in names}))
    for path in outputs:
        if path.suffix.lower() == ".gif":
            save_gif(anim, path)
        else:
            save_mp4(anim, path, CANVAS_PRESETS.get(args.canvas), min_seconds=args.min_seconds)
        print(f"saved: {path}")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    warnings.showwarning = lambda message, *_: print(f"warning: {message}", file=sys.stderr)
    try:
        run_render(args)
    except (ValueError, OSError, RuntimeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
