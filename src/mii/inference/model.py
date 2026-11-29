"""Loads the model bundle written by the research notebooks and scores mammograms with it.

Bundle formats (bundle.json):
  * v4 ("format": "mii-bundle-3", notebooks 20-26): fine-tuned CNNs, two views per breast, BWM-MCDM,
    calibrated output, breast-masked Grad-CAM; research/mii_v4.py. Current model (mii-cbis-3.0).
  * v3 ("framework": "pytorch", notebooks 10-14): frozen encoders + BWM-MCDM; research/mii_fm.py.
  * v2 (Keras .h5, notebooks 00-04): research/cdss_utils.py; needs the optional "inference-v2" extra.

Where the bundle comes from (first match wins):
  1. MII_BUNDLE_DIR  - an unzipped bundle folder (local development, tests)
  2. MII_MODEL_VERSION + MII_STORAGE_CONNECTION - downloads <version>.zip from the private
     Azure Blob container MII_MODEL_CONTAINER (default "models") into MII_CACHE_DIR, then unzips it.
The bundle is refused if any file's SHA-256 differs from checksums.json (FR-24).

v4 responses also carry, per view, the heat-map mapped back onto the original image (FR-11): the canvas is
the breast crop, flipped so the chest wall is on the left and stretched to 1152 x 896, so the map is
resized to the crop box, flipped back and placed at the crop position.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

HEATMAP_MAX_SIDE = 1024  # long side of the stored original-geometry heat-map (the viewer scales it up)


def heat_to_original(heat: Any, img: Any, pp: dict[str, Any], crop_box: Any) -> tuple[Any, dict[str, Any]]:
    """Undo canvas_with_masks(): canvas-sized heat (0-1) -> heat on the original image's pixel grid.

    crop_box is mii_core.breast_crop_box(img) (masked crop, mask, (x, y, w, h)); the flip decision is the same
    rule canvas_with_masks() uses, applied to the same masked crop, so the map lands where the model looked.
    """
    import cv2  # noqa: PLC0415
    import numpy as np  # noqa: PLC0415

    height, width = img.shape[:2]
    if pp.get("CROP_BREAST", True):
        crop, _, (x, y, w, h) = crop_box
    else:
        crop, (x, y, w, h) = img, (0, 0, width, height)
    half = crop.shape[1] // 2
    flipped = bool(pp.get("ORIENT_LEFT", True) and crop[:, :half].sum() < crop[:, half:].sum())
    local = cv2.resize(np.asarray(heat, np.float32), (int(w), int(h)), interpolation=cv2.INTER_LINEAR)
    if flipped:
        local = cv2.flip(local, 1)
    full = np.zeros((height, width), np.float32)
    full[y : y + h, x : x + w] = local
    geometry = {
        "original_size": [int(width), int(height)],
        "crop_box": [int(x), int(y), int(w), int(h)],
        "flipped": flipped,
    }
    return full, geometry


def encode_heat_png(full: Any) -> str:
    """8-bit grey PNG of the heat (0-1), long side at most HEATMAP_MAX_SIDE, base64."""
    import cv2  # noqa: PLC0415
    import numpy as np  # noqa: PLC0415

    h, w = full.shape[:2]
    scale = min(1.0, HEATMAP_MAX_SIDE / max(h, w))
    small = cv2.resize(full, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
    ok, png = cv2.imencode(".png", np.clip(small * 255.0, 0, 255).astype(np.uint8))
    if not ok:
        raise ValueError("could not encode the heat-map")
    return base64.b64encode(png.tobytes()).decode()


_REPO = Path(__file__).resolve().parents[3]
RESEARCH_DIR = Path(os.environ.get("MII_RESEARCH_DIR", _REPO / "research"))


def _research(framework: str = "pytorch"):
    """Import the research code the bundle was made with: the app runs the same code as the notebooks.
    Returns (helpers module with verify_checksums/heatmap_signature, predictor class)."""
    if str(RESEARCH_DIR) not in sys.path:
        sys.path.insert(0, str(RESEARCH_DIR))
    if framework == "pytorch-v4":
        import mii_core  # noqa: PLC0415
        import mii_v4  # noqa: PLC0415

        return mii_core, mii_v4.CDSSPredictor
    if framework == "pytorch":
        import mii_core  # noqa: PLC0415
        import mii_fm  # noqa: PLC0415

        return mii_core, mii_fm.CDSSPredictor
    import cdss_utils  # noqa: PLC0415

    return cdss_utils, cdss_utils.CDSSPredictor


def bundle_framework(bundle_dir: Path) -> str:
    meta = json.loads((Path(bundle_dir) / "bundle.json").read_text())
    if meta.get("format") == "mii-bundle-3":
        return "pytorch-v4"
    return str(meta.get("framework", "keras"))


def download_bundle(version: str, connection: str, container: str = "models", cache_dir: str | None = None) -> Path:
    """Fetch <version>.zip from Azure Blob storage and unzip it once into the cache folder."""
    from azure.storage.blob import BlobServiceClient  # noqa: PLC0415

    target = Path(cache_dir or tempfile.gettempdir()) / "mii-bundles" / version
    if (target / "bundle.json").exists():
        return target
    target.mkdir(parents=True, exist_ok=True)
    zpath = target.with_suffix(".zip")
    blob = BlobServiceClient.from_connection_string(connection).get_blob_client(container, f"{version}.zip")
    with open(zpath, "wb") as f:
        blob.download_blob(max_concurrency=4).readinto(f)
    with zipfile.ZipFile(zpath) as z:
        z.extractall(target)
    zpath.unlink()
    return target


def resolve_bundle_dir() -> Path:
    local = os.environ.get("MII_BUNDLE_DIR")
    if local:
        return Path(local)
    version, conn = os.environ.get("MII_MODEL_VERSION"), os.environ.get("MII_STORAGE_CONNECTION")
    if version and conn:
        container = os.environ.get("MII_MODEL_CONTAINER", "models")
        return download_bundle(version, conn, container, os.environ.get("MII_CACHE_DIR"))
    raise RuntimeError("Set MII_BUNDLE_DIR (local) or MII_MODEL_VERSION + MII_STORAGE_CONNECTION (Azure).")


class BundleModel:
    """Wraps research CDSSPredictor with bundle checks and byte-level input/output for the API."""

    def __init__(self, bundle_dir: str | os.PathLike[str]):
        self.dir = Path(bundle_dir)
        self.framework = bundle_framework(self.dir)
        self.U, predictor_cls = _research(self.framework)
        bad = self.U.verify_checksums(str(self.dir)) if (self.dir / "checksums.json").exists() else ["checksums.json"]
        if bad:
            raise ValueError(f"Bundle {self.dir} failed its checksum check: {bad[:5]}")
        if self.framework.startswith("pytorch"):
            threads = int(os.environ.get("MII_TORCH_THREADS", "0")) or None  # 0 = one thread per vCPU
            self.predictor = predictor_cls(str(self.dir), device="cpu", threads=threads)
        else:
            self.predictor = predictor_cls(str(self.dir))
        self.meta = self.predictor.meta
        card = self.dir / "model_card.json"
        self.model_card: dict[str, Any] = json.loads(card.read_text()) if card.exists() else {}

    @property
    def max_views(self) -> int:
        """2 for v4 bundles (CC + MLO of one breast), 1 for older bundles."""
        return 2 if self.framework == "pytorch-v4" else 1

    def warm_up(self) -> None:
        """Score one golden case once, so the first clinician request does not pay the start-up cost."""
        gj = self.dir / "golden" / "expected.json"
        if gj.exists():
            case = json.loads(gj.read_text())["cases"][0]
            files = [str(self.dir / "golden" / f) for f in case.get("files", [case["file"]])][: self.max_views]
            self.predictor.predict(files if self.max_views > 1 else files[0], with_heatmap=True)

    @property
    def version(self) -> str:
        return str(self.meta["version"])

    @property
    def bundle_sha256(self) -> str:
        """Fingerprint of the whole bundle: the SHA-256 of checksums.json, which lists every file's SHA-256."""
        return hashlib.sha256((self.dir / "checksums.json").read_bytes()).hexdigest()

    def validate(self, atol: float = 1e-4) -> dict[str, Any]:
        """FR-24: score every golden case through the same path as clinical requests and compare."""
        gj = self.dir / "golden" / "expected.json"
        if not gj.exists():
            return {"passed": False, "reason": "the bundle has no golden set", "cases": []}
        golden = json.loads(gj.read_text())
        cases = []
        for case in golden["cases"]:
            files = case.get("files", [case["file"]])[: self.max_views]
            uploads = [((self.dir / "golden" / f).read_bytes(), Path(f).name) for f in files]
            got = self.predict_files(uploads, with_heatmap=False)
            diff = abs(float(got["probability_malignant"]) - float(case["probability_malignant"]))
            cases.append(
                {
                    "files": files,
                    "expected": case["probability_malignant"],
                    "got": got["probability_malignant"],
                    "diff": round(diff, 6),
                    "tier_ok": got["risk_tier"] == case["risk_tier"],
                }
            )
        passed = bool(cases) and all(c["diff"] <= atol and c["tier_ok"] for c in cases)
        return {
            "passed": passed,
            "atol": atol,
            "max_diff": max((c["diff"] for c in cases), default=None),
            "model_version": self.version,
            "bundle_sha256": self.bundle_sha256,
            "cases": cases,
        }

    def predict_bytes(self, data: bytes, filename: str, with_heatmap: bool = True) -> dict[str, Any]:
        """Score one uploaded mammogram (DICOM, PNG or JPEG bytes)."""
        return self.predict_files([(data, filename)], with_heatmap=with_heatmap)

    def predict_files(self, uploads: list[tuple[bytes, str]], with_heatmap: bool = True) -> dict[str, Any]:
        """Score one breast: one image, or (v4 bundles) its CC and MLO images together."""
        import cv2  # noqa: PLC0415

        if not 1 <= len(uploads) <= self.max_views:
            raise ValueError(f"this model takes 1 to {self.max_views} image(s) of the same breast")
        t0 = time.time()
        paths = []
        try:
            for data, filename in uploads:
                suffix = Path(filename).suffix.lower() or ".png"
                with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                    tmp.write(data)
                    paths.append(tmp.name)
            arg = paths if self.max_views > 1 else paths[0]
            res = self.predictor.predict(arg, with_heatmap=with_heatmap)
            originals = []
            if with_heatmap and self.framework == "pytorch-v4":
                pp = self.meta["preprocessing"]
                for path, view in zip(paths, res["views"], strict=True):
                    img = self.U.read_mammogram(path)
                    full, geometry = heat_to_original(view["heatmap"], img, pp, self.U.breast_crop_box(img))
                    originals.append({"heatmap_original_png_base64": encode_heat_png(full), "geometry": geometry})
        finally:
            for p in paths:
                os.unlink(p)
        out = {k: v for k, v in res.items() if k not in ("heatmap", "heatmaps", "overlay_bgr", "views")}

        def encode(overlay: Any, heat: Any) -> dict[str, Any]:
            ok, png = cv2.imencode(".png", overlay)
            return {
                "heatmap_png_base64": base64.b64encode(png.tobytes()).decode() if ok else None,
                "heatmap_signature": self.U.heatmap_signature(heat),
            }

        if with_heatmap:
            out.update(encode(res["overlay_bgr"], res["heatmap"]))
            if "views" in res:
                out["views"] = [encode(v["overlay_bgr"], v["heatmap"]) for v in res["views"]]
                for view, original in zip(out["views"], originals, strict=False):
                    view.update(original)
        out["latency_s"] = round(time.time() - t0, 3)
        return out
