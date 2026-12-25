import numpy as np
import pytest

from pixelmotion import Scene

SKY, GROUND = (41, 173, 255), (0, 135, 81)
SKIN, SHIRT, HAIR = (255, 204, 170), (255, 0, 77), (29, 43, 83)


@pytest.fixture
def art():
    """Gambar 48x40: langit, tanah, dan karakter kecil. Balikannya (rgb, mask)."""
    rgb = np.empty((40, 48, 3), np.uint8)
    rgb[:28], rgb[28:] = SKY, GROUND
    mask = np.zeros((40, 48), bool)
    for rows, cols, color in (
        (slice(10, 13), slice(19, 29), HAIR),
        (slice(13, 20), slice(20, 28), SKIN),
        (slice(20, 33), slice(18, 30), SHIRT),
    ):
        rgb[rows, cols], mask[rows, cols] = color, True
    return rgb, mask


@pytest.fixture
def scene(art):
    return Scene.from_image(art[0], art[1])
