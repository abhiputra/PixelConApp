"""pixelmotion: ubah pixel art diam jadi loop pendek, export ke GIF atau MP4.

    scene = Scene.from_image(img, mask=mask, pixel_size=8)
    anim = render_frames(scene, Settings(bob=2, glitch=0.3, crt=0.5))
    save_gif(anim, "out.gif")
    save_mp4(anim, "out.mp4", canvas=(1080, 1920))
"""

from .export import CANVAS_PRESETS, save_gif, save_mp4
from .render import Animation, render_frames
from .scene import FPS_CHOICES, Scene, Settings, detect_pixel_size
from .selection import Selection

__all__ = [
    "Animation",
    "CANVAS_PRESETS",
    "FPS_CHOICES",
    "Scene",
    "Selection",
    "Settings",
    "detect_pixel_size",
    "render_frames",
    "save_gif",
    "save_mp4",
]
