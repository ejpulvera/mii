"""FR-11 / TC-11: the heat-map is mapped back onto the original image (right breasts not mirrored).

Needs OpenCV (the inference extra); skipped in the web-only test environment.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "research"))
C = pytest.importorskip("mii_core")

from mii.inference.model import encode_heat_png, heat_to_original  # noqa: E402

PP = {"IMG_H": 1152, "IMG_W": 896, "CROP_BREAST": True, "ORIENT_LEFT": True, "APPLY_CLAHE": False}


def mammogram(right_side: bool) -> np.ndarray:
    """A 2000 x 1500 'image' with a bright breast on one side and a dark background."""
    img = np.zeros((2000, 1500), np.uint8)
    x0, x1 = (900, 1500) if right_side else (0, 600)
    img[200:1800, x0:x1] = 180
    return img


@pytest.mark.parametrize("right_side", [False, True])
def test_canvas_spot_lands_on_the_same_tissue(right_side: bool) -> None:
    img = mammogram(right_side)
    canvas, mask, _ = C.canvas_with_masks(img, PP)
    heat = np.zeros(canvas.shape, np.float32)
    heat[500:560, 100:160] = 1.0  # a spot near the chest wall, which is always on the canvas's left
    full, geometry = heat_to_original(heat, img, PP, C.breast_crop_box(img))
    assert geometry["flipped"] is right_side
    assert full.shape == img.shape
    ys, xs = np.nonzero(full > 0.5)
    x, y, w, h = geometry["crop_box"]
    assert y <= ys.min() and ys.max() < y + h
    # chest wall: left edge of a left breast's crop, right edge of a right breast's crop (not mirrored)
    if right_side:
        assert xs.mean() > x + w / 2
    else:
        assert xs.mean() < x + w / 2
    assert full[img == 0].max() == 0  # no heat on the background


def test_png_is_small_and_grey() -> None:
    import base64

    png = base64.b64decode(encode_heat_png(np.ones((4000, 3000), np.float32)))
    decoded = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED)
    assert decoded.ndim == 2 and max(decoded.shape) == 1024 and decoded.max() == 255
