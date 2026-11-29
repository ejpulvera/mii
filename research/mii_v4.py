"""
mii_v4.py -- v4 pipeline: fine-tuned high-resolution CNNs (Petrini & Kim recipe), two views per
breast, BWM-MCDM on features from patients the CNNs never saw, calibrated output, breast-masked
Grad-CAM. Shared numpy helpers are in mii_core.py; the classifier head comes from mii_fm.py.

Leakage control (the two-part split):
  part A  (70% of training patients) fine-tunes every CNN; 15% of A's patients = early stopping
  part B  (30%) never seen by any CNN: BWM-MCDM, MI, classifier, all model choices (patient CV)
  calib   (00a's 15%) never seen: Platt calibration + triage thresholds
  test    official CBIS-DDSM test patients: used once, at the end
  external: CMMD (digital, biopsy-confirmed) and INbreast

Recipe from Petrini & Kim (IJIST 2026; arXiv 2503.19945): 224 x 224 lesion-patch pre-training using
CBIS-DDSM's ROI outlines (5 classes), then whole-image fine-tuning at 1152 x 896 with two extra
convolutional blocks on top of the backbone. Their best CBIS-DDSM results on the original split:
single-view AUC 0.834, two-view 0.866.
"""
from __future__ import annotations

import functools
import gc
import json
import math
import os
import time

import cv2
import numpy as np
import pandas as pd
import torch
import torch.nn as nn
import torch.nn.functional as tnf

import mii_core as C
from mii_fm import MLP, configure_torch, free_memory, gpu_summary  # noqa: F401  (re-exported for notebooks)

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], np.float32)

# name -> timm model. Petrini & Kim found EfficientNet and DenseNet among the best on CBIS-DDSM; a
# 2026 benchmark found a fine-tuned ResNet-50 beat mammography foundation models in-distribution.
BACKBONES = {
    "EfficientNetB3": "efficientnet_b3.ra2_in1k",
    "DenseNet121": "densenet121.tv_in1k",
    "ResNet50": "resnet50.a1_in1k",
    "EfficientNetB0": "efficientnet_b0.ra_in1k",
    "ConvNeXtTiny": "convnext_tiny.fb_in22k_ft_in1k",
    "ResNet18": "resnet18.a1_in1k",          # smoke test only
}


def library_versions() -> dict:
    import sklearn, timm  # noqa: E401
    return {"torch": torch.__version__, "timm": timm.__version__, "numpy": np.__version__, "pandas": pd.__version__,
            "scikit-learn": sklearn.__version__, "opencv": cv2.__version__,
            "device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu"}


# ===========================================================================
# 1. Model
# ===========================================================================
class MammoNet(nn.Module):
    """Backbone (fully convolutional) -> two conv blocks ("top", as in Petrini & Kim) -> global average
    -> dropout -> 1 logit. top_stride=1 (v4 default) keeps the backbone's resolution (36 x 28 at
    1152 x 896) so Grad-CAM can point at a lesion; Petrini & Kim used 2 (18 x 14). The pooled top-block output (feat_dim values) is the feature vector used by
    BWM-MCDM; its last conv map is what Grad-CAM explains. patch_head is only used in patch pre-training."""

    def __init__(self, timm_name: str, pretrained: bool = True, feat_dim: int = 512, n_patch_classes: int = 5,
                 top_stride: int = 1):
        super().__init__()
        import timm
        self.timm_name, self.feat_dim, self.top_stride = timm_name, feat_dim, top_stride
        self.backbone = timm.create_model(timm_name, pretrained=pretrained, num_classes=0, global_pool="")
        c = self.backbone.num_features
        self.patch_head = nn.Linear(c, n_patch_classes)
        self.top = nn.Sequential(
            nn.Conv2d(c, feat_dim, 3, stride=top_stride, padding=1, bias=False), nn.BatchNorm2d(feat_dim), nn.ReLU(inplace=True),
            nn.Conv2d(feat_dim, feat_dim, 3, padding=1, bias=False), nn.BatchNorm2d(feat_dim), nn.ReLU(inplace=True))
        self.drop = nn.Dropout(0.3)
        self.fc = nn.Linear(feat_dim, 1)

    def patch_logits(self, x):
        return self.patch_head(self.backbone.forward_features(x).mean(dim=(2, 3)))

    def feature_map(self, x):
        return self.top(self.backbone.forward_features(x))

    def forward(self, x):
        return self.fc(self.drop(self.feature_map(x).mean(dim=(2, 3)))).squeeze(1)


def to_tensor(gray_batch: np.ndarray) -> torch.Tensor:
    """uint8 (B, H, W) -> ImageNet-normalised float32 (B, 3, H, W)."""
    x = gray_batch.astype(np.float32)[:, None] / 255.0
    x = np.repeat(x, 3, axis=1)
    x = (x - IMAGENET_MEAN[None, :, None, None]) / IMAGENET_STD[None, :, None, None]
    return torch.from_numpy(np.ascontiguousarray(x, dtype=np.float32))


# ===========================================================================
# 2. Canvas cache (images + breast masks + lesion masks)
# ===========================================================================
def cache_v4(df: pd.DataFrame, cache_root: str, pp: dict, lesions: pd.DataFrame | None = None,
             overwrite: bool = False) -> pd.DataFrame:
    """Pre-process every image once: cache/<dataset>/v4_<H>x<W>/<image_id>.png (canvas), _breast.png
    (breast mask) and _lesion<k>.png (each ROI outline, when known). Adds columns canvas, breast,
    lesion_masks ('|'-joined) and lesion_classes ('|'-joined 1-4)."""
    tag = f"v4_{int(pp['IMG_H'])}x{int(pp['IMG_W'])}"
    out = os.path.join(cache_root, str(df["dataset"].iloc[0]), tag)
    os.makedirs(out, exist_ok=True)
    by_img = lesions.groupby("image_id") if lesions is not None and len(lesions) else None
    rows, t0, skipped = [], time.time(), 0
    for i, r in enumerate(df.itertuples()):
        cv_p, bm_p = os.path.join(out, f"{r.image_id}.png"), os.path.join(out, f"{r.image_id}_breast.png")
        les = by_img.get_group(r.image_id) if by_img is not None and r.image_id in by_img.groups else None
        les_paths = [os.path.join(out, f"{r.image_id}_lesion{k}.png") for k in range(0 if les is None else len(les))]
        if overwrite or not os.path.exists(cv_p) or not all(os.path.exists(p) for p in les_paths):
            img = C.read_mammogram(r.path)
            masks = []
            if les is not None:
                for cand in les["roi_candidates"]:
                    m = C.load_roi_mask(cand, img.shape)
                    masks.append(m if m is not None else np.zeros(img.shape, np.uint8))
            canvas, bm, lm = C.canvas_with_masks(img, pp, masks)
            cv2.imwrite(cv_p, canvas)
            cv2.imwrite(bm_p, bm.astype(np.uint8) * 255)
            for p, m in zip(les_paths, lm):
                cv2.imwrite(p, m.astype(np.uint8) * 255)
        keep = []
        if les is not None:
            for p, c in zip(les_paths, les["lesion_class"]):
                m = cv2.imread(p, cv2.IMREAD_GRAYSCALE)
                if m is not None and (m > 0).sum() >= 4:
                    keep.append((p, int(c)))
                else:
                    skipped += 1
        rows.append({"canvas": cv_p, "breast": bm_p, "lesion_masks": "|".join(p for p, _ in keep),
                     "lesion_classes": "|".join(str(c) for _, c in keep)})
        if (i + 1) % 250 == 0:
            print(f"  cached {i + 1}/{len(df)} images ({time.time() - t0:.0f}s)")
    if skipped:
        print(f"  {skipped} lesion outlines were empty after pre-processing (outside the breast mask) and are ignored")
    return pd.concat([df.reset_index(drop=True), pd.DataFrame(rows)], axis=1)


@functools.lru_cache(maxsize=256)
def _read(path: str) -> np.ndarray:
    g = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    if g is None:
        raise FileNotFoundError(path)
    return g


# ===========================================================================
# 3. Datasets
# ===========================================================================
def _crop(img, cy, cx, size):
    h, w = img.shape
    half = size // 2
    pad = np.pad(img, half, mode="constant")
    return pad[cy:cy + size, cx:cx + size]       # (cy, cx) in original coords = top-left in padded


def _augment(g: np.ndarray, rng, rotate=10.0, scale=0.1, vflip=True, intensity=0.1, rot90=False) -> np.ndarray:
    if rot90:
        g = np.rot90(g, int(rng.integers(0, 4))).copy()
    if vflip and rng.random() < 0.5:
        g = cv2.flip(g, 0)
    if rotate or scale:
        h, w = g.shape
        M = cv2.getRotationMatrix2D((w / 2, h / 2), rng.uniform(-rotate, rotate), 1 + rng.uniform(-scale, scale))
        M[:, 2] += rng.uniform(-0.04, 0.04, 2) * (w, h)
        g = cv2.warpAffine(g, M, (w, h), borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    if intensity:
        gamma = np.exp(rng.uniform(-intensity, intensity) * 2)
        g = np.clip(((g / 255.0) ** gamma) * 255 * (1 + rng.uniform(-intensity, intensity)), 0, 255).astype(np.uint8)
    return g


class PatchDataset(torch.utils.data.Dataset):
    """224 x 224 patches drawn on the fly from cached canvases (Petrini & Kim / Shen et al. patch stage).
    Half the patches are centred inside a lesion outline (class 1-4: benign/malignant mass/calcification),
    half are background breast tissue away from any outline (class 0). Validation patches are fixed."""

    def __init__(self, df: pd.DataFrame, size=224, per_image=20, train=True, seed=42):
        self.items = [(r.canvas, r.breast, [p for p in str(r.lesion_masks).split("|") if p],
                       [int(c) for c in str(r.lesion_classes).split("|") if c]) for r in df.itertuples()]
        self.size, self.per_image, self.train, self.seed, self.epoch = size, per_image, train, seed, 0

    def set_epoch(self, e):
        self.epoch = e

    def __len__(self):
        return len(self.items) * self.per_image

    def __getitem__(self, i):
        rng = np.random.default_rng((self.seed, i, self.epoch if self.train else 0))
        canvas_p, breast_p, les_p, les_c = self.items[i // self.per_image]
        g, bm = _read(canvas_p), _read(breast_p) > 0
        s, h, w = self.size, g.shape[0], g.shape[1]
        label = 0
        if les_p and rng.random() < 0.5:
            k = int(rng.integers(len(les_p)))
            ys, xs = np.nonzero(_read(les_p[k]))
            j = int(rng.integers(len(ys)))
            cy = int(np.clip(ys[j] + rng.integers(-s // 6, s // 6 + 1), 0, h - 1))
            cx = int(np.clip(xs[j] + rng.integers(-s // 6, s // 6 + 1), 0, w - 1))
            label = les_c[k]
        else:
            union = np.zeros_like(bm)
            for p in les_p:
                union |= _read(p) > 0
            ys, xs = np.nonzero(bm)
            if len(ys) == 0:
                ys, xs = np.array([h // 2]), np.array([w // 2])
            for _ in range(25):
                j = int(rng.integers(len(ys)))
                cy, cx = int(ys[j]), int(xs[j])
                if _crop(union.astype(np.uint8), cy, cx, s).mean() < 0.02:
                    break
        patch = _crop(g, cy, cx, s)
        if self.train:
            patch = _augment(patch, rng, rotate=0, scale=0, vflip=True, intensity=0.1, rot90=True)
        return to_tensor(patch[None])[0], label


class FullDataset(torch.utils.data.Dataset):
    def __init__(self, df: pd.DataFrame, train=False, seed=42):
        self.paths, self.labels = df["canvas"].tolist(), df["label"].astype(np.float32).to_numpy()
        self.train, self.seed, self.epoch = train, seed, 0

    def set_epoch(self, e):
        self.epoch = e

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, i):
        g = cv2.imread(self.paths[i], cv2.IMREAD_GRAYSCALE)
        if self.train:
            g = _augment(g, np.random.default_rng((self.seed, i, self.epoch)))
        return to_tensor(g[None])[0], self.labels[i]


# ===========================================================================
# 4. Training (resumable, OOM-safe, mixed precision for training only)
# ===========================================================================
def _auc(y, p):
    from sklearn.metrics import roc_auc_score
    return float(roc_auc_score(y, p)) if len(np.unique(y)) == 2 else float("nan")


@torch.no_grad()
def predict_full(model, df, cfg, device, batch=None) -> np.ndarray:
    model.eval()
    dl = torch.utils.data.DataLoader(FullDataset(df), batch_size=batch or cfg["V4_EVAL_BATCH"], shuffle=False,
                                     num_workers=cfg["V4_NUM_WORKERS"])
    return np.concatenate([torch.sigmoid(model(x.to(device)).float()).cpu().numpy() for x, _ in dl])


@torch.no_grad()
def predict_patches(model, ds, cfg, device) -> tuple[np.ndarray, np.ndarray]:
    model.eval()
    dl = torch.utils.data.DataLoader(ds, batch_size=64, shuffle=False, num_workers=cfg["V4_NUM_WORKERS"])
    probs, ys = [], []
    for x, y in dl:
        probs.append(torch.softmax(model.patch_logits(x.to(device)).float(), 1).cpu().numpy()); ys.append(y.numpy())
    return np.concatenate(probs), np.concatenate(ys)


def train_stage(model: MammoNet, stage: str, train_ds, val_fn, cfg: dict, ckpt_dir: str, device, log=print) -> dict:
    """One training stage ('patch' or 'full'). Saves <stage>_last.pt (everything needed to resume)
    after every epoch and <stage>_best.pt (weights only) when the validation score improves.
    Re-running after a stopped session continues from the last finished epoch.
    CUDA out-of-memory: the micro-batch is halved and gradient accumulation doubled (same effective
    batch), and the epoch restarts from the last checkpoint."""
    os.makedirs(ckpt_dir, exist_ok=True)
    S = stage.upper()
    last_p, best_p = os.path.join(ckpt_dir, f"{stage}_last.pt"), os.path.join(ckpt_dir, f"{stage}_best.pt")
    epochs, patience = cfg[f"V4_{S}_EPOCHS"], cfg[f"V4_{S}_PATIENCE"]
    eff = cfg[f"V4_{S}_BATCH"]
    micro = cfg.get(f"V4_{S}_MICRO", eff)
    amp = bool(cfg.get("V4_TRAIN_AMP", True)) and device.type == "cuda"
    head = list(model.patch_head.parameters()) if stage == "patch" else list(model.top.parameters()) + list(model.fc.parameters())
    head_ids = {id(p) for p in head}
    body = [p for p in model.parameters() if id(p) not in head_ids]
    lr = cfg[f"V4_{S}_LR"]
    opt = torch.optim.AdamW([{"params": body, "lr": lr}, {"params": head, "lr": lr * 10}], weight_decay=1e-4)
    warm = 1
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda e: (e + 1) / warm if e < warm else
                                              0.5 * (1 + math.cos(math.pi * (e - warm) / max(1, epochs - warm))))
    # torch.amp.GradScaler arrived in PyTorch 2.3; Paperspace images may ship 2.1 (torch.cuda.amp.GradScaler)
    scaler = torch.amp.GradScaler("cuda", enabled=amp) if hasattr(torch.amp, "GradScaler") else torch.cuda.amp.GradScaler(enabled=amp)
    if stage == "full":
        pos = float(np.mean(train_ds.labels))
        loss_fn = nn.BCEWithLogitsLoss(pos_weight=torch.tensor((1 - pos) / max(pos, 1e-6), device=device))
    else:
        loss_fn = nn.CrossEntropyLoss()
    st = {"epoch": 0, "best": -1.0, "bad": 0, "history": [], "micro": micro}
    if os.path.exists(last_p):
        ck = torch.load(last_p, map_location="cpu", weights_only=False)
        model.load_state_dict(ck["model"]); opt.load_state_dict(ck["opt"]); sched.load_state_dict(ck["sched"])
        scaler.load_state_dict(ck["scaler"]); st = ck["state"]
        log(f"  [{stage}] resuming after epoch {st['epoch']} (best val {st['best']:.4f})")
    if st["epoch"] >= epochs or st["bad"] >= patience:
        log(f"  [{stage}] already finished ({st['epoch']} epochs, best val {st['best']:.4f})")
        model.load_state_dict(torch.load(best_p, map_location="cpu", weights_only=True), strict=False)
        return st
    model.to(device)
    while st["epoch"] < epochs and st["bad"] < patience:
        e = st["epoch"]
        micro = st["micro"]
        accum = max(1, eff // micro)
        if hasattr(train_ds, "set_epoch"):
            train_ds.set_epoch(e)
        dl = torch.utils.data.DataLoader(train_ds, batch_size=micro, shuffle=True, drop_last=True,
                                         num_workers=cfg["V4_NUM_WORKERS"], pin_memory=device.type == "cuda",
                                         generator=torch.Generator().manual_seed(cfg["SEED"] + e))
        t0, tot, n = time.time(), 0.0, 0
        try:
            model.train()
            opt.zero_grad(set_to_none=True)
            for k, (x, y) in enumerate(dl):
                x, y = x.to(device, non_blocking=True), y.to(device, non_blocking=True)
                with torch.autocast("cuda", dtype=torch.float16, enabled=amp):
                    out = model.patch_logits(x) if stage == "patch" else model(x)
                    loss = loss_fn(out.float(), y.long() if stage == "patch" else y.float()) / accum
                scaler.scale(loss).backward()
                if (k + 1) % accum == 0:
                    scaler.unscale_(opt); nn.utils.clip_grad_norm_(model.parameters(), 5.0)
                    scaler.step(opt); scaler.update(); opt.zero_grad(set_to_none=True)
                tot += float(loss.detach()) * accum * len(y); n += len(y)
        except torch.cuda.OutOfMemoryError:
            del dl
            opt.zero_grad(set_to_none=True); free_memory()
            if micro <= 1:
                raise
            st["micro"] = max(1, micro // 2)
            log(f"  [{stage}] CUDA out of memory at micro-batch {micro}; retrying epoch {e + 1} at {st['micro']} "
                f"(gradient accumulation keeps the effective batch at {eff})")
            if os.path.exists(last_p):
                ck = torch.load(last_p, map_location="cpu", weights_only=False)
                model.load_state_dict(ck["model"]); opt.load_state_dict(ck["opt"]); sched.load_state_dict(ck["sched"])
            continue
        sched.step()
        score = float(val_fn(model))
        st["epoch"] = e + 1
        st["history"].append({"epoch": e + 1, "train_loss": tot / max(n, 1), "val": score, "s": time.time() - t0})
        if score > st["best"] + 1e-4:
            st["best"], st["bad"] = score, 0
            torch.save({k: v.detach().float().cpu() for k, v in model.state_dict().items()}, best_p)
        else:
            st["bad"] += 1
        torch.save({"model": model.state_dict(), "opt": opt.state_dict(), "sched": sched.state_dict(),
                    "scaler": scaler.state_dict(), "state": st}, last_p)
        log(f"  [{stage}] epoch {e + 1}/{epochs}: loss {tot / max(n, 1):.4f} | val {score:.4f} | best {st['best']:.4f} "
            f"| {time.time() - t0:.0f}s" + (" | early stop" if st["bad"] >= patience else ""))
    model.load_state_dict(torch.load(best_p, map_location="cpu", weights_only=True), strict=False)
    return st


def train_backbone(name: str, parts: dict, cfg: dict, model_dir: str, device, log=print) -> dict:
    """Patch pre-training (optional) then whole-image fine-tuning of one backbone on part A only.
    Validation = part A's held-out 15% of patients (A_val). Returns the final weights path."""
    d = os.path.join(model_dir, name)
    os.makedirs(d, exist_ok=True)
    final = os.path.join(d, "final.pt")
    if os.path.exists(final):
        log(f"[{name}] already trained: {final}")
        return {"path": final}
    pretrained = not cfg.get("V4_RANDOM_INIT", False)
    model = MammoNet(BACKBONES[name], pretrained=pretrained, feat_dim=cfg["V4_FEAT_DIM"], top_stride=cfg.get("V4_TOP_STRIDE", 1))
    if cfg.get("V4_GRAD_CHECKPOINT", True) and hasattr(model.backbone, "set_grad_checkpointing"):
        model.backbone.set_grad_checkpointing(True)
    info = {}
    if cfg.get("V4_PATCH_PRETRAIN", True):
        has_les = parts["A"][parts["A"]["lesion_masks"].astype(str) != ""]
        tr = PatchDataset(has_les, cfg["V4_PATCH_SIZE"], cfg["V4_PATCHES_PER_IMAGE"], train=True, seed=cfg["SEED"])
        va_df = parts["A_val"][parts["A_val"]["lesion_masks"].astype(str) != ""]
        va = PatchDataset(va_df, cfg["V4_PATCH_SIZE"], 8, train=False, seed=cfg["SEED"])

        def patch_val(m):
            pr, yy = predict_patches(m, va, cfg, device)
            return _auc(np.isin(yy, [2, 4]).astype(int), pr[:, 2] + pr[:, 4])
        log(f"[{name}] patch pre-training: {len(tr)} patches/epoch from {len(has_les)} images; "
            f"validation {len(va)} fixed patches (score = malignant-patch AUC)")
        info["patch"] = train_stage(model, "patch", tr, patch_val, cfg, d, device, log)
    tr = FullDataset(parts["A"], train=True, seed=cfg["SEED"])

    def full_val(m):
        return _auc(parts["A_val"]["label"].to_numpy(), predict_full(m, parts["A_val"], cfg, device))
    log(f"[{name}] whole-image fine-tuning at {cfg['IMG_H']} x {cfg['IMG_W']}: {len(tr)} images; validation {len(parts['A_val'])} images (score = AUC)")
    info["full"] = train_stage(model, "full", tr, full_val, cfg, d, device, log)
    sd = {k: v.detach().float().cpu() for k, v in model.state_dict().items() if not k.startswith("patch_head")}
    torch.save(sd, final)
    json.dump({"name": name, "timm": BACKBONES[name], "feat_dim": cfg["V4_FEAT_DIM"], "top_stride": cfg.get("V4_TOP_STRIDE", 1),
               "best_val_auc_full": info["full"]["best"], "best_val_auc_patch": info.get("patch", {}).get("best"),
               "history": {k: v["history"] for k, v in info.items()}}, open(os.path.join(d, "final.json"), "w"), indent=1)
    del model; free_memory()
    return {"path": final, **info}


def load_backbone(name: str, path: str, feat_dim: int, device="cpu", timm_name: str | None = None, top_stride: int = 1) -> MammoNet:
    m = MammoNet(timm_name or BACKBONES[name], pretrained=False, feat_dim=feat_dim, top_stride=top_stride)
    missing, unexpected = m.load_state_dict(torch.load(path, map_location="cpu", weights_only=True), strict=False)
    assert not unexpected and all(k.startswith("patch_head") for k in missing), (missing, unexpected)
    m.eval()
    for p in m.parameters():
        p.requires_grad_(False)
    return m.to(device)


@torch.no_grad()
def extract(model: MammoNet, df: pd.DataFrame, cfg: dict, device) -> tuple[np.ndarray, np.ndarray]:
    """Pooled top-block features (float32, no autocast) and the CNN's own probability, per image."""
    model.eval()
    dl = torch.utils.data.DataLoader(FullDataset(df), batch_size=cfg["V4_EVAL_BATCH"], shuffle=False,
                                     num_workers=cfg["V4_NUM_WORKERS"])
    F, P = [], []
    for x, _ in dl:
        a = model.feature_map(x.to(device)).float()
        f = a.mean(dim=(2, 3))
        F.append(f.cpu().numpy()); P.append(torch.sigmoid(model.fc(f)).squeeze(1).cpu().numpy())
    return np.concatenate(F).astype(np.float32), np.concatenate(P)


# ===========================================================================
# 5. CDSS predictor: one breast (1 or 2 views) in, calibrated probability + masked heat-maps out
# ===========================================================================
class CDSSPredictor:
    """Wraps a v4 bundle (bundle.json "format": "mii-bundle-3"). predict() takes one image path or a
    list of the CC and MLO images of the same breast. Grad-CAM of the final (breast-level) output on
    every backbone's top conv map, per view, multiplied by the breast mask so nothing outside the
    breast can light up, then fused across backbones by their contribution."""

    def __init__(self, bundle_dir: str, device: str = "cpu", threads: int | None = None):
        self.dir = bundle_dir
        with open(os.path.join(bundle_dir, "bundle.json")) as f:
            self.meta = json.load(f)
        if self.meta.get("format") != "mii-bundle-3":
            raise ValueError("Not a v4 bundle (format mii-bundle-3)")
        if threads:
            torch.set_num_threads(int(threads))
        self.device = torch.device(device)
        self.models, self.cols = {}, {}
        for a in self.meta["encoder_order"]:
            e = self.meta["encoders"][a]
            self.models[a] = load_backbone(a, os.path.join(bundle_dir, e["file"]), e["feat_dim"], self.device, e["timm"],
                                           e.get("top_stride", 2))
            zv = np.asarray(self.meta["zero_var_keep"][a], dtype=int)
            self.cols[a] = torch.as_tensor(zv[np.asarray(self.meta["selected"][a], dtype=int)], dtype=torch.long)
        s = json.load(open(os.path.join(bundle_dir, "scaler.json")))
        self.mean = torch.tensor(s["mean"], dtype=torch.float32, device=self.device)
        self.scale = torch.tensor(s["scale"], dtype=torch.float32, device=self.device)
        self.mlp = MLP(int(self.meta["classifier"]["input_dim"]))
        self.mlp.load_state_dict(torch.load(os.path.join(bundle_dir, self.meta["classifier"]["file"]),
                                            map_location="cpu", weights_only=True))
        self.mlp.to(self.device).eval()

    @property
    def version(self):
        return self.meta["version"]

    def preprocess_masks(self, path: str):
        canvas, bm, _ = C.canvas_with_masks(C.read_mammogram(path), self.meta["preprocessing"])
        return canvas, bm

    def preprocess(self, path: str) -> np.ndarray:
        return self.preprocess_masks(path)[0]

    def predict(self, paths, with_heatmap: bool = True, canvases=None) -> dict:
        t0 = time.time()
        paths = [paths] if isinstance(paths, str) else list(paths)
        if not 1 <= len(paths) <= 2:
            raise ValueError("give one image, or the two views (CC and MLO) of the same breast")
        views = canvases if canvases is not None else [self.preprocess_masks(p) for p in paths]
        with torch.set_grad_enabled(with_heatmap):
            maps, feats = {}, []
            for a, m in self.models.items():
                maps[a] = []
                pooled = []
                for canvas, _ in views:
                    with torch.no_grad():
                        A = m.feature_map(to_tensor(canvas[None]).to(self.device)).float()
                    if with_heatmap:
                        A = A.detach().requires_grad_(True)
                    maps[a].append(A)
                    pooled.append(A.mean(dim=(2, 3))[0])
                P = torch.stack(pooled)
                breast = torch.cat([P.mean(0), P.max(0).values])
                feats.append(breast[self.cols[a].to(self.device)])
            z = (torch.cat(feats) - self.mean) / self.scale
            logit = self.mlp(z[None])[0, 0]
            raw = float(torch.sigmoid(logit).detach())
            p = float(C.apply_platt([raw], self.meta.get("calibration"))[0])
            tier = str(C.assign_tier([p], self.meta["thresholds"])[0])
            out = {"probability_malignant": round(p, 4), "probability_uncalibrated": round(raw, 4), "risk_tier": tier,
                   "thresholds": self.meta["thresholds"], "model_contributions": self.meta["block_importance"],
                   "n_views": len(views), "n_features_used": int(sum(len(v) for v in self.meta["selected"].values())),
                   "model_version": self.meta["version"], "latency_s": None}
            if with_heatmap:
                logit.backward()
                out["views"] = []
                for v, (canvas, bm) in enumerate(views):
                    cams = {}
                    for a in self.models:
                        A = maps[a][v]
                        if A.grad is None:
                            cams[a] = np.zeros(canvas.shape, np.float32); continue
                        w = A.grad.mean(dim=(2, 3), keepdim=True)
                        cam = torch.relu((w * A).sum(dim=1))[0].detach().cpu().numpy()
                        cam = cv2.resize(cam, (canvas.shape[1], canvas.shape[0]), interpolation=cv2.INTER_LINEAR) * bm
                        cams[a] = cam / cam.max() if cam.max() > 0 else cam
                    fused = C.fuse_cams(cams, self.meta["block_importance"]) * bm
                    out["views"].append({"heatmap": fused, "heatmaps": cams, "overlay_bgr": C.overlay(canvas, fused)})
                out["heatmap"], out["overlay_bgr"] = out["views"][0]["heatmap"], out["views"][0]["overlay_bgr"]
        out["latency_s"] = round(time.time() - t0, 3)
        return out


# ===========================================================================
# 6. Packaging helpers (notebook 26)
# ===========================================================================
def make_golden_set(bundle_dir: str, test_img: pd.DataFrame, test_breasts: pd.DataFrame, n: int = 10, seed: int = 42) -> dict:
    """n test breasts (half malignant, two views where available) copied into golden/inputs with the
    outputs the bundle gives on CPU; the app's parity test must reproduce them."""
    import hashlib, shutil  # noqa: E401
    gdir = os.path.join(bundle_dir, "golden", "inputs")
    if os.path.isdir(os.path.dirname(gdir)):
        shutil.rmtree(os.path.dirname(gdir))
    os.makedirs(gdir)
    tb = test_breasts.sort_values("n_views", ascending=False)
    pos = tb[tb.label == 1].head(n // 2) if len(tb[tb.label == 1]) else tb.head(0)
    neg = tb[tb.label == 0].head(n - len(pos))
    pred = CDSSPredictor(bundle_dir, device="cpu")
    cases = []
    for i, b in enumerate(pd.concat([pos, neg]).itertuples()):
        files, hashes = [], []
        for j, r in enumerate(np.asarray(b.rows, int)):
            src = test_img.iloc[r]["path"]
            name = f"{i + 1:02d}_{j + 1}_{os.path.basename(src)}"
            shutil.copy(src, os.path.join(gdir, name))
            files.append(f"inputs/{name}")
        views = [pred.preprocess_masks(os.path.join(bundle_dir, "golden", f)) for f in files]
        hashes = [hashlib.sha256(np.ascontiguousarray(c).tobytes()).hexdigest() for c, _ in views]
        res = pred.predict([os.path.join(bundle_dir, "golden", f) for f in files], with_heatmap=True, canvases=views)
        cases.append({"files": files, "file": files[0], "breast_id": b.breast_id, "true_label": int(b.label),
                      "probability_malignant": res["probability_malignant"], "risk_tier": res["risk_tier"],
                      "preprocessed_sha256": hashes[0], "preprocessed_sha256_all": hashes,
                      "heatmap": C.heatmap_signature(res["heatmap"])})
    golden = {"model_version": pred.meta["version"], "unit": "breast", "cases": cases}
    json.dump(golden, open(os.path.join(bundle_dir, "golden", "expected.json"), "w"), indent=1)
    return golden


def check_golden(bundle_dir: str, atol: float = 1e-4) -> pd.DataFrame:
    golden = json.load(open(os.path.join(bundle_dir, "golden", "expected.json")))
    pred = CDSSPredictor(bundle_dir, device="cpu")
    th = pred.meta["thresholds"]
    rows = []
    for c in golden["cases"]:
        res = pred.predict([os.path.join(bundle_dir, "golden", f) for f in c["files"]], with_heatmap=False)
        diff = abs(res["probability_malignant"] - c["probability_malignant"])
        near = min(abs(c["probability_malignant"] - th["t_low"]), abs(c["probability_malignant"] - th["t_high"])) <= atol
        ok = res["risk_tier"] == c["risk_tier"] or near
        rows.append({"breast": c["breast_id"], "views": len(c["files"]), "expected": c["probability_malignant"],
                     "got": res["probability_malignant"], "abs_diff": diff, "tier_ok": ok, "passed": diff <= atol and ok})
    return pd.DataFrame(rows)


def build_model_card(meta: dict, art: dict, result_dir: str, train_info: dict, cfg: dict) -> dict:
    """Model card (Mitchell et al., 2019) shown on the MII model-card screen (FR-25)."""
    th = meta["thresholds"]
    y, p = art["test"]["y"], art["test"]["p_cal"]
    internal = C.compute_metrics(y, p)
    auc, lo, hi = C.bootstrap_auc_ci(y, p, seed=cfg["SEED"])
    _, cal = C.calibration_report(y, p)

    def clean(d):
        return {k: (round(float(v), 4) if isinstance(v, (float, np.floating, int, np.integer)) and not isinstance(v, bool) else v)
                for k, v in d.items()}
    ext = pd.read_csv(os.path.join(result_dir, "external_validation.csv")).to_dict("records") \
        if os.path.exists(os.path.join(result_dir, "external_validation.csv")) else []
    loc = pd.read_csv(os.path.join(result_dir, "gradcam_localisation_summary.csv")).to_dict("records") \
        if os.path.exists(os.path.join(result_dir, "gradcam_localisation_summary.csv")) else []
    return {
        "name": "MII (Mammographic Implicit Insight) risk-triage model",
        "version": meta["version"],
        "unit": "breast (CC and MLO views together; one view also accepted)",
        "intended_use": "Decision support for ordering screening mammograms by reading priority. Not a diagnosis; every case is read by a radiologist.",
        "training_data": train_info,
        "method": {"backbones": {a: meta["encoders"][a]["timm"] for a in meta["encoder_order"]},
                   "training": "lesion-patch pre-training then whole-image fine-tuning at "
                               f"{meta['preprocessing']['IMG_H']} x {meta['preprocessing']['IMG_W']} (Petrini & Kim recipe), on part A patients only",
                   "feature_selection": f"BWM-MCDM, {meta['bwm']['scale']} scale, cut-off '{meta['bwm']['rule']}' chosen by CV on part B patients",
                   "features_kept": {a: len(v) for a, v in meta["selected"].items()},
                   "classifier": "Dense 128 -> Dropout .5 -> Dense 64 -> Dropout .3 -> sigmoid (ICIIBMS head), Platt-calibrated on calibration patients",
                   "explanation": "Grad-CAM of the breast-level output per view, restricted to the breast, fused by backbone contribution"},
        "thresholds": {k: round(float(v), 4) for k, v in th.items()},
        "internal_test": dict(clean(internal), ROC_AUC_95CI=[round(lo, 4), round(hi, 4)], **{k: round(v, 4) for k, v in cal.items()}),
        "triage_on_internal_test": {t: clean(r) for t, r in C.tier_table(y, p, th).to_dict("index").items()},
        "external_validation": [clean(r) for r in ext],
        "heatmap_localisation": [clean(r) for r in loc],
        "limitations": [
            "Trained on digitised film (CBIS-DDSM); see the external validation on digital mammograms (CMMD, INbreast).",
            "Trained only on breasts with a finding (benign or malignant); it is not a normal-vs-abnormal screening model.",
            "INbreast labels are BI-RADS based, not biopsy results.",
            "Not validated on Filipino screening populations.",
            "Heat-maps show where the model looked, not proof of a finding.",
            "Research prototype; not a cleared medical device.",
        ],
        "library_versions": {k: v for k, v in library_versions().items() if k != "device"},
        "created": time.strftime("%Y-%m-%d"),
    }
