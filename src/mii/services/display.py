"""Pictures for the viewer (FR-15): the mammogram as an 8-bit PNG and the heat-map as a coloured, see-through PNG.

The heat-map was mapped back to the original image's geometry by the inference service (FR-11), so both
pictures share the same aspect ratio and are simply stacked; opacity is a browser setting.
"""

from __future__ import annotations

import io

import numpy as np
from PIL import Image

from mii.domain.images import FileKind

MAX_SIDE = 2048  # enough for a laptop screen; the full file stays in storage

# Warm colour ramp (dark red -> orange -> yellow), chosen to stand out on grey tissue; alpha follows the heat.
_STOPS = np.array([[0.0, 120, 20, 30], [0.4, 200, 50, 30], [0.7, 245, 140, 30], [1.0, 255, 235, 120]], np.float32)
_LUT = np.stack([np.interp(np.linspace(0, 1, 256), _STOPS[:, 0], _STOPS[:, i]) for i in (1, 2, 3)], axis=1)


def _png(img: Image.Image) -> bytes:
    out = io.BytesIO()
    img.save(out, format="PNG", optimize=False)
    return out.getvalue()


def mammogram_png(data: bytes, kind: str) -> bytes:
    if FileKind(kind) is FileKind.DICOM:
        import pydicom

        ds = pydicom.dcmread(io.BytesIO(data))
        px = ds.pixel_array.astype(np.float32)
        if str(ds.get("PhotometricInterpretation", "")) == "MONOCHROME1":
            px = px.max() - px
        px -= px.min()
        img = Image.fromarray((px / max(float(px.max()), 1e-6) * 255).astype(np.uint8), "L")
    else:
        img = Image.open(io.BytesIO(data)).convert("L")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    return _png(img)


def heatmap_png(grey_png: bytes, size: tuple[int, int]) -> bytes:
    """Colour the stored 8-bit heat (0 = no influence) and scale it to the displayed mammogram's size."""
    heat = Image.open(io.BytesIO(grey_png)).convert("L").resize(size, Image.Resampling.BILINEAR)
    h = np.asarray(heat)
    rgba = np.zeros((*h.shape, 4), np.uint8)
    rgba[..., :3] = _LUT[h].astype(np.uint8)
    rgba[..., 3] = np.clip(h.astype(np.float32) * 1.15, 0, 255).astype(np.uint8)  # faint heat stays faint
    return _png(Image.fromarray(rgba, "RGBA"))


def overlay_png(mammogram: bytes, heat_rgba: bytes, opacity: float = 0.55) -> bytes:
    """Mammogram with the heat-map blended in, for the PDF report (the viewer blends in the browser instead)."""
    base = Image.open(io.BytesIO(mammogram)).convert("RGBA")
    heat = Image.open(io.BytesIO(heat_rgba)).convert("RGBA").resize(base.size)
    a = (np.asarray(heat)[..., 3].astype(np.float32) * opacity).astype(np.uint8)
    heat.putalpha(Image.fromarray(a, "L"))
    return _png(Image.alpha_composite(base, heat).convert("RGB"))
