"""Viewer pictures (FR-15): mammograms become 8-bit PNGs; heat-maps become see-through colour PNGs of the same size."""

from __future__ import annotations

import io
from collections.abc import Callable

import numpy as np
from PIL import Image

from mii.services.display import MAX_SIDE, heatmap_png, mammogram_png


def test_dicom_and_png_become_grey_png(make_dicom: Callable[..., bytes], make_image: Callable[..., bytes]) -> None:
    for data, kind in (
        (make_dicom(900, 1200), "dicom"),
        (make_image(900, 1200), "png"),
        (make_image(900, 1200, "JPEG"), "jpeg"),
    ):
        img = Image.open(io.BytesIO(mammogram_png(data, kind)))
        assert img.mode == "L" and img.size == (900, 1200)


def test_large_images_are_scaled_down(make_image: Callable[..., bytes]) -> None:
    img = Image.open(io.BytesIO(mammogram_png(make_image(3000, 4000), "png")))
    assert max(img.size) == MAX_SIDE


def test_heatmap_is_transparent_where_there_is_no_heat() -> None:
    grey = np.zeros((100, 80), np.uint8)
    grey[40:60, 30:50] = 255
    out = io.BytesIO()
    Image.fromarray(grey).save(out, format="PNG")
    rgba = np.asarray(Image.open(io.BytesIO(heatmap_png(out.getvalue(), (160, 200)))))
    assert rgba.shape == (200, 160, 4)
    assert rgba[0, 0, 3] == 0 and rgba[100, 80, 3] == 255
