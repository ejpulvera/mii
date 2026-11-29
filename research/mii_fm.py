"""
mii_fm.py -- PyTorch side of the v3 pipeline: frozen encoders, feature extraction, the
ICIIBMS classifier head, Grad-CAM and the CDSS predictor the MII app wraps.

Why frozen encoders: in v2.3 the CNN feature extractors were fine-tuned on the same training
images whose features then trained the classifier, so the classifier looked far better on
training patients than on new ones (AUC 0.82 vs 0.65 on test and 0.55 on calibration patients).
A frozen encoder never sees our labels, so that leak cannot happen. Mammo-CLIP (Ghosh et al.,
MICCAI 2024; CC BY 4.0) was pre-trained on UPMC screening mammograms and VinDr-Mammo, not on
CBIS-DDSM or INbreast, so both test sets stay unseen.

GPU / CPU use follows the v2.3 notebooks: one encoder resident at a time (load -> extract ->
save -> release), small inference batches, automatic batch halving on CUDA out-of-memory,
resumable per-encoder feature files, and float32 (TF32 off) so GPU results match the CPU app.
"""
from __future__ import annotations

import gc
import json
import os
import time

import cv2
import numpy as np
import pandas as pd
import torch
import torch.nn as nn

import mii_core as C

MAMMOCLIP_MEAN, MAMMOCLIP_STD = 0.3089279, 0.25053555408335154   # Mammo-CLIP pre-training statistics
IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], np.float32)

# name -> how to build it, where the weights come from, input normalisation, input scale, feature size
ENCODER_SPECS = {
    "MammoCLIP-B5": {"source": "mammoclip", "arch": "efficientnet-b5", "repo": "shawn24/Mammo-CLIP",
                     "file": "Pre-trained-checkpoints/b5-model-best-epoch-7.tar",
                     "ckpt_name": "tf_efficientnet_b5_ns-detect", "norm": "mammoclip", "scale": 1.0, "dim": 2048},
    "MammoCLIP-B2": {"source": "mammoclip", "arch": "efficientnet-b2", "repo": "shawn24/Mammo-CLIP",
                     "file": "Pre-trained-checkpoints/b2-model-best-epoch-10.tar",
                     "ckpt_name": "tf_efficientnetv2-detect", "norm": "mammoclip", "scale": 1.0, "dim": 1408},
    # ImageNet CNNs (frozen, timm weights) -- same families as the ICIIBMS study
    "DenseNet169":    {"source": "timm", "arch": "densenet169.tv_in1k", "norm": "imagenet", "scale": 0.5, "dim": 1664},
    "ResNet50":       {"source": "timm", "arch": "resnet50.tv_in1k", "norm": "imagenet", "scale": 0.5, "dim": 2048},
    "EfficientNetB3": {"source": "timm", "arch": "efficientnet_b3.ra2_in1k", "norm": "imagenet", "scale": 0.5, "dim": 1536},
}


# ===========================================================================
# 0. Devices, seeds, versions
# ===========================================================================
def configure_torch(cfg: dict, seed: int | None = None) -> torch.device:
    """Seeds + full float32 (TF32 off, so A4000 results match the CPU app) + device choice."""
    seed = cfg["SEED"] if seed is None else seed
    C.set_seeds(seed)
    torch.manual_seed(seed)
    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False
    torch.backends.cudnn.benchmark = False
    want = cfg.get("FM_DEVICE", "auto")
    if want == "auto":
        want = "cuda" if torch.cuda.is_available() else "cpu"
    return torch.device(want)


def gpu_summary() -> str:
    if not torch.cuda.is_available():
        return "no CUDA GPU (running on CPU)"
    p = torch.cuda.get_device_properties(0)
    free, total = torch.cuda.mem_get_info()
    return f"{p.name} | {total / 2**30:.1f} GB total, {free / 2**30:.1f} GB free | TF32 off (float32 like the CPU app)"


def free_memory():
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def library_versions() -> dict:
    import sklearn, scipy
    out = {"torch": torch.__version__, "numpy": np.__version__, "pandas": pd.__version__,
           "scikit-learn": sklearn.__version__, "scipy": scipy.__version__, "opencv": cv2.__version__}
    for mod in ("timm", "efficientnet_pytorch"):
        try:
            out[mod] = __import__(mod).__version__
        except Exception:
            out[mod] = "not installed"
    out["device"] = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu"
    return out


# ===========================================================================
# 1. Encoders
# ===========================================================================
def build_net(spec: dict) -> nn.Module:
    """Architecture only (no weights)."""
    if spec["source"] == "mammoclip":
        from efficientnet_pytorch import EfficientNet
        net = EfficientNet.from_name(spec["arch"])
        del net._fc                    # Mammo-CLIP's image encoder has no classification layer
        net.set_swish(memory_efficient=False)
        return net
    import timm
    return timm.create_model(spec["arch"], pretrained=False, num_classes=0)


class Encoder(nn.Module):
    """A frozen encoder plus its own input preparation. feature_map() returns the last
    convolutional map (used for Grad-CAM); features = its global average (as in Mammo-CLIP)."""

    def __init__(self, name: str, spec: dict, net: nn.Module):
        super().__init__()
        self.name, self.spec, self.net = name, spec, net.eval()
        for p in self.net.parameters():
            p.requires_grad_(False)

    def prepare(self, canvases: np.ndarray) -> torch.Tensor:
        """uint8 (B, H, W) canvases -> float32 (B, 3, h, w) normalised for this encoder."""
        x = canvases.astype(np.float32)
        if self.spec["norm"] == "mammoclip":
            lo = x.reshape(len(x), -1).min(1)[:, None, None]
            hi = x.reshape(len(x), -1).max(1)[:, None, None]
            x = (x - lo) / np.maximum(hi - lo, 1e-6)
            x = (x - MAMMOCLIP_MEAN) / MAMMOCLIP_STD
            x = np.repeat(x[:, None], 3, axis=1)
        else:
            s = float(self.spec.get("scale", 1.0))
            if s != 1.0:
                h, w = canvases.shape[1:]
                size = (max(32, int(round(w * s))), max(32, int(round(h * s))))
                x = np.stack([cv2.resize(c, size, interpolation=cv2.INTER_AREA) for c in canvases]).astype(np.float32)
            x = x / 255.0
            x = np.repeat(x[:, None], 3, axis=1)
            x = (x - IMAGENET_MEAN[None, :, None, None]) / IMAGENET_STD[None, :, None, None]
        return torch.from_numpy(np.ascontiguousarray(x, dtype=np.float32))

    def feature_map(self, x: torch.Tensor) -> torch.Tensor:
        if self.spec["source"] == "mammoclip":
            return self.net.extract_features(x)
        return self.net.forward_features(x)


def _load_checkpoint(path: str):
    try:
        return torch.load(path, map_location="cpu", weights_only=True)
    except Exception:
        # The Mammo-CLIP .tar also stores its training config (not just tensors). It comes from the
        # authors' Hugging Face repository, so it is loaded in full once, here, and only the image
        # encoder's tensors are kept; everything later loads plain tensor files (weights_only=True).
        return torch.load(path, map_location="cpu", weights_only=False)


def export_encoder(name: str, cfg: dict, encoders_dir: str, download_dir: str) -> str:
    """Write models/v3/encoders/<name>.pt (float32 state_dict, image encoder only) + <name>.json."""
    spec = ENCODER_SPECS[name]
    os.makedirs(encoders_dir, exist_ok=True)
    out = os.path.join(encoders_dir, f"{name}.pt")
    net = build_net(spec)
    if cfg.get("FM_RANDOM_WEIGHTS"):
        torch.manual_seed(cfg["SEED"])
        net = build_net(spec)              # smoke test: random weights, nothing downloaded
        source = "random (smoke test)"
    elif spec["source"] == "mammoclip":
        p = os.path.join(download_dir, spec["file"])
        if not os.path.exists(p):   # put the .tar there by hand if Hugging Face cannot be reached
            from huggingface_hub import hf_hub_download
            p = hf_hub_download(spec["repo"], spec["file"], local_dir=download_dir)
        ckpt = _load_checkpoint(p)
        name_in_ckpt = ckpt["config"]["model"]["image_encoder"]["name"]
        if name_in_ckpt != spec["ckpt_name"]:
            raise ValueError(f"{name}: checkpoint encoder is '{name_in_ckpt}', expected '{spec['ckpt_name']}'")
        sd = {k[len("image_encoder."):]: v for k, v in ckpt["model"].items() if k.startswith("image_encoder.")}
        net.load_state_dict(sd, strict=True)
        source = f"huggingface.co/{spec['repo']}/{spec['file']}"
        del ckpt
        if cfg.get("FM_DELETE_DOWNLOADS", True) and os.path.exists(p):
            os.remove(p)                   # the .tar also holds the text encoder (1.6 GB); only the image part is kept
    else:
        import timm
        net = timm.create_model(spec["arch"], pretrained=True, num_classes=0)
        source = f"timm:{spec['arch']}"
    sd = {k: v.detach().float().contiguous() for k, v in net.state_dict().items()}
    torch.save(sd, out)
    with open(os.path.join(encoders_dir, f"{name}.json"), "w") as f:
        json.dump({"name": name, "spec": spec, "source": source, "sha256": C.sha256(out),
                   "params": int(sum(v.numel() for v in sd.values() if v.dtype.is_floating_point))}, f, indent=1)
    return out


def load_encoder(name: str, path: str, device="cpu", spec: dict | None = None) -> Encoder:
    spec = spec or ENCODER_SPECS[name]
    net = build_net(spec)
    net.load_state_dict(torch.load(path, map_location="cpu", weights_only=True), strict=True)
    return Encoder(name, spec, net).to(device)


# ===========================================================================
# 2. Feature extraction (one encoder at a time, resumable, OOM-safe)
# ===========================================================================
class CanvasDataset(torch.utils.data.Dataset):
    def __init__(self, paths):
        self.paths = list(paths)

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, i):
        g = cv2.imread(self.paths[i], cv2.IMREAD_GRAYSCALE)
        if g is None:
            raise FileNotFoundError(self.paths[i])
        return g


def _collate(batch):
    return np.stack(batch)


def extract_features(enc: Encoder, paths, cfg: dict, device) -> np.ndarray:
    """Pooled features for a list of canvas PNGs. Halves the batch on CUDA out-of-memory
    (floor 1, up to FM_OOM_RETRIES times) instead of crashing the session."""
    batch = int(cfg.get("FM_EXTRACT_BATCH", 4))
    retries = int(cfg.get("FM_OOM_RETRIES", 3))
    amp = bool(cfg.get("FM_AMP", False)) and device.type == "cuda"
    while True:
        try:
            loader = torch.utils.data.DataLoader(CanvasDataset(paths), batch_size=batch, shuffle=False,
                                                 num_workers=int(cfg.get("FM_NUM_WORKERS", 2)), collate_fn=_collate)
            out = []
            with torch.inference_mode():
                for canv in loader:
                    x = enc.prepare(canv).to(device, non_blocking=True)
                    with torch.autocast("cuda", dtype=torch.float16, enabled=amp):
                        a = enc.feature_map(x)
                    out.append(a.float().mean(dim=(2, 3)).cpu().numpy())
            return np.concatenate(out).astype(np.float32)
        except torch.cuda.OutOfMemoryError:
            free_memory()
            if retries <= 0 or batch <= 1:
                raise
            retries -= 1
            batch = max(1, batch // 2)
            print(f"  [{enc.name}] CUDA out of memory; retrying at batch size {batch}")


# ===========================================================================
# 3. Classifier: ICIIBMS head (Dense128-ReLU-Drop.5-Dense64-ReLU-Drop.3-sigmoid) in PyTorch
# ===========================================================================
class MLP(nn.Module):
    def __init__(self, input_dim: int):
        super().__init__()
        self.input_dim = input_dim
        self.net = nn.Sequential(nn.Linear(input_dim, 128), nn.ReLU(), nn.Dropout(0.5),
                                 nn.Linear(128, 64), nn.ReLU(), nn.Dropout(0.3), nn.Linear(64, 1))

    def forward(self, x):
        return self.net(x)          # logits; sigmoid gives the probability


def _auc(y, p):
    from sklearn.metrics import roc_auc_score
    return roc_auc_score(y, p) if len(np.unique(y)) == 2 else np.nan


def train_mlp(Xtr, ytr, cfg, Xva=None, yva=None, epochs=None, seed=None):
    """Early stopping on validation AUC (best epoch's weights kept) when a validation set is given;
    otherwise exactly `epochs` epochs (the final model). Class-weighted BCE. Runs on CPU: the
    feature tables are small and CPU keeps results identical run to run."""
    seed = cfg["SEED"] if seed is None else seed
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    Xtr_t = torch.from_numpy(np.asarray(Xtr, np.float32)); ytr_t = torch.from_numpy(np.asarray(ytr, np.float32))
    model = MLP(Xtr_t.shape[1])
    opt = torch.optim.AdamW(model.parameters(), lr=cfg.get("FM_NN_LR", 1e-3), weight_decay=cfg.get("FM_NN_WD", 1e-4))
    pos = max(float(ytr_t.sum()), 1.0); neg = max(len(ytr_t) - pos, 1.0)
    loss_fn = nn.BCEWithLogitsLoss(pos_weight=torch.tensor(neg / pos) if cfg.get("USE_CLASS_WEIGHT", True) else None)
    max_epochs = epochs or cfg.get("FM_NN_MAX_EPOCHS", 200)
    patience = cfg.get("FM_NN_PATIENCE", 15)
    bs = cfg.get("FM_NN_BATCH", 64)
    hist = {"loss": [], "auc": [], "val_loss": [], "val_auc": []}
    best = (-np.inf, 0, None)
    for ep in range(max_epochs):
        model.train()
        order = rng.permutation(len(Xtr_t))
        tot = 0.0
        for i in range(0, len(order), bs):
            b = order[i:i + bs]
            opt.zero_grad()
            loss = loss_fn(model(Xtr_t[b]).squeeze(1), ytr_t[b])
            loss.backward(); opt.step()
            tot += float(loss) * len(b)
        hist["loss"].append(tot / len(order))
        hist["auc"].append(_auc(ytr, predict_proba(model, Xtr)))
        if Xva is not None:
            pva = predict_proba(model, Xva)
            with torch.no_grad():
                vl = float(loss_fn(model(torch.from_numpy(np.asarray(Xva, np.float32))).squeeze(1),
                                   torch.from_numpy(np.asarray(yva, np.float32))))
            va = _auc(yva, pva)
            hist["val_loss"].append(vl); hist["val_auc"].append(va)
            if va > best[0] + 1e-6:
                best = (va, ep + 1, {k: v.clone() for k, v in model.state_dict().items()})
            elif ep + 1 - best[1] >= patience:
                break
    if Xva is not None and best[2] is not None:
        model.load_state_dict(best[2])
        return model, best[1], hist
    return model, max_epochs, hist


def predict_proba(model: MLP, X) -> np.ndarray:
    model.eval()
    with torch.no_grad():
        return torch.sigmoid(model(torch.from_numpy(np.asarray(X, np.float32)))).squeeze(1).numpy()


def _fit_scaler(X):
    mean = X.mean(axis=0).astype(np.float64)
    scale = X.std(axis=0).astype(np.float64)
    scale[scale == 0] = 1.0           # same rule as sklearn's StandardScaler
    return mean, scale


def _scale(X, sc):
    return ((np.asarray(X, np.float64) - sc[0]) / sc[1]).astype(np.float32)


def cv_mlp(name, X, y, groups, cfg, X_test=None, y_test=None, block_slices=None, verbose=True):
    """5-fold CV grouped by patient. In each fold: scaler fitted on the training part, an inner
    15% of those patients for early stopping, out-of-fold predictions on the held-out fold, and
    (ICIIBMS reporting style) the fold model's metrics on the test set."""
    from sklearn.model_selection import GroupKFold, GroupShuffleSplit
    y = np.asarray(y).astype(int)
    oof = np.full(len(y), np.nan)
    rows, hists, test_probs, best_epochs, block_drop = [], [], [], [], []
    rng = np.random.default_rng(cfg["SEED"])
    for fold, (tr, va) in enumerate(GroupKFold(n_splits=cfg["N_FOLDS"]).split(X, y, groups)):
        t0 = time.time()
        inner = GroupShuffleSplit(n_splits=1, test_size=cfg.get("FM_INNER_VAL", 0.15), random_state=cfg["SEED"] + fold)
        itr, iva = next(inner.split(X[tr], y[tr], np.asarray(groups)[tr]))
        itr, iva = tr[itr], tr[iva]
        sc = _fit_scaler(X[itr])
        model, best_ep, h = train_mlp(_scale(X[itr], sc), y[itr], cfg, _scale(X[iva], sc), y[iva], seed=cfg["SEED"] + fold)
        oof[va] = predict_proba(model, _scale(X[va], sc))
        hists.append(h); best_epochs.append(best_ep)
        row = {"Fold": fold + 1, "Val_AUC": _auc(y[va], oof[va]), "Best_epoch": best_ep}
        if X_test is not None:
            p = predict_proba(model, _scale(X_test, sc))
            test_probs.append(p)
            row.update(C.compute_metrics(y_test, p))
        row["Time_s"] = time.time() - t0
        rows.append(row)
        if block_slices:
            base = _auc(y[va], oof[va]); drops = {}
            Xva = _scale(X[va], sc)
            for blk, sl in block_slices.items():
                Xp = Xva.copy(); Xp[:, sl] = Xp[rng.permutation(len(Xp))][:, sl]
                drops[blk] = base - _auc(y[va], predict_proba(model, Xp))
            block_drop.append(drops)
        if verbose:
            msg = f"[{name}] fold {fold + 1}: OOF AUC={row['Val_AUC']:.4f} | best epoch {best_ep}"
            if X_test is not None:
                msg += f" | test AUC={row['ROC_AUC']:.4f} MCC={row['MCC']:.4f}"
            print(msg + f" ({row['Time_s']:.1f}s)")
    out = {"name": name, "folds": pd.DataFrame(rows), "histories": hists, "oof": oof,
           "oof_auc": _auc(y, oof), "best_epochs": best_epochs, "n_features": X.shape[1],
           "test_probs": np.array(test_probs) if test_probs else None}
    if block_slices:
        out["block_importance"] = pd.DataFrame(block_drop).mean().to_dict()
    return out


def fit_final_mlp(X, y, cfg, epochs: int):
    """Final classifier on ALL training patients, trained for the median best epoch found in CV
    (no early-stopping data left over, and no test data involved)."""
    sc = _fit_scaler(X)
    model, _, h = train_mlp(_scale(X, sc), np.asarray(y).astype(int), cfg, epochs=max(1, int(epochs)))
    return model, sc, h


def plot_histories(hists, title):
    import matplotlib.pyplot as plt
    n = len(hists)
    fig, axs = plt.subplots(n, 2, figsize=(14, 3.2 * n), squeeze=False)
    fig.suptitle(title)
    for i, h in enumerate(hists):
        axs[i, 0].plot(h["auc"], label="Training AUC"); axs[i, 0].plot(h["val_auc"], "--", label="Validation AUC")
        axs[i, 0].set_title(f"AUC (fold {i + 1})"); axs[i, 0].legend()
        axs[i, 1].plot(h["loss"], label="Training loss"); axs[i, 1].plot(h["val_loss"], "--", label="Validation loss")
        axs[i, 1].set_title(f"Loss (fold {i + 1})"); axs[i, 1].legend()
    plt.tight_layout()
    return fig


def save_classifier(model: MLP, sc, bundle_dir: str):
    torch.save({k: v.float() for k, v in model.state_dict().items()}, os.path.join(bundle_dir, "classifier.pt"))
    with open(os.path.join(bundle_dir, "scaler.json"), "w") as f:
        json.dump({"mean": [float(v) for v in sc[0]], "scale": [float(v) for v in sc[1]]}, f)


# ===========================================================================
# 4. CDSS predictor (what the MII inference service wraps) + Grad-CAM
# ===========================================================================
class CDSSPredictor:
    """Loads a v3 bundle and scores one raw mammogram end to end, on CPU by default.

    Grad-CAM (Selvaraju et al., 2017) is computed for the FINAL output: the encoders run once
    without gradients, their last conv maps are then made differentiable and pushed through
    pooling -> selected columns -> scaler -> classifier. One backward pass gives every encoder's
    gradient, so heat-maps cost a few milliseconds instead of a pass back through each CNN."""

    def __init__(self, bundle_dir: str, device: str = "cpu", threads: int | None = None):
        self.dir = bundle_dir
        with open(os.path.join(bundle_dir, "bundle.json")) as f:
            self.meta = json.load(f)
        if self.meta.get("framework") != "pytorch":
            raise ValueError("Not a v3 (PyTorch) bundle; use cdss_utils.CDSSPredictor for v2 bundles.")
        if threads:
            torch.set_num_threads(int(threads))
        self.device = torch.device(device)
        self.encoders, self.cols = {}, {}
        for a in self.meta["encoder_order"]:
            e = self.meta["encoders"][a]
            self.encoders[a] = load_encoder(a, os.path.join(bundle_dir, e["file"]), self.device, e["spec"])
            zv = np.asarray(self.meta["zero_var_keep"][a], dtype=int)
            self.cols[a] = torch.as_tensor(zv[np.asarray(self.meta["selected"][a], dtype=int)], dtype=torch.long)
        with open(os.path.join(bundle_dir, "scaler.json")) as f:
            s = json.load(f)
        self.mean = torch.tensor(s["mean"], dtype=torch.float32, device=self.device)
        self.scale = torch.tensor(s["scale"], dtype=torch.float32, device=self.device)
        self.mlp = MLP(int(self.meta["classifier"]["input_dim"]))
        self.mlp.load_state_dict(torch.load(os.path.join(bundle_dir, self.meta["classifier"]["file"]),
                                            map_location="cpu", weights_only=True))
        self.mlp.to(self.device).eval()

    @property
    def version(self):
        return self.meta["version"]

    def preprocess(self, path: str) -> np.ndarray:
        return C.preprocess_file(path, self.meta["preprocessing"])

    def _forward(self, canvas: np.ndarray, need_grad: bool):
        maps, feats = {}, []
        for a, enc in self.encoders.items():
            with torch.no_grad():
                A = enc.feature_map(enc.prepare(canvas[None]).to(self.device)).float()
            if need_grad:
                A = A.detach().requires_grad_(True)
            maps[a] = A
            feats.append(A.mean(dim=(2, 3))[0][self.cols[a].to(self.device)])
        z = (torch.cat(feats) - self.mean) / self.scale
        logit = self.mlp(z[None])[0, 0]
        return logit, maps

    def predict(self, path: str, with_heatmap: bool = True, canvas: np.ndarray | None = None) -> dict:
        t0 = time.time()
        g = self.preprocess(path) if canvas is None else canvas
        with torch.set_grad_enabled(with_heatmap):
            logit, maps = self._forward(g, with_heatmap)
            p = float(torch.sigmoid(logit).detach())
            tier = str(C.assign_tier([p], self.meta["thresholds"])[0])
            out = {"probability_malignant": round(p, 4), "risk_tier": tier,
                   "thresholds": self.meta["thresholds"],
                   "model_contributions": self.meta["block_importance"],
                   "n_features_used": int(sum(len(v) for v in self.meta["selected"].values())),
                   "model_version": self.meta["version"], "latency_s": None}
            if with_heatmap:
                logit.backward()
                cams = {}
                for a, A in maps.items():
                    w = A.grad.mean(dim=(2, 3), keepdim=True)
                    cam = torch.relu((w * A).sum(dim=1))[0].detach().cpu().numpy()
                    cam = cv2.resize(cam, (g.shape[1], g.shape[0]), interpolation=cv2.INTER_LINEAR)
                    cams[a] = cam / cam.max() if cam.max() > 0 else cam
                fused = C.fuse_cams(cams, self.meta["block_importance"])
                out["heatmaps"] = cams
                out["heatmap"] = fused
                out["overlay_bgr"] = C.overlay(g, fused)
        out["latency_s"] = round(time.time() - t0, 3)
        return out


# ===========================================================================
# 5. Packaging helpers (notebook 14)
# ===========================================================================
def make_golden_set(bundle_dir: str, test_df: pd.DataFrame, n: int = 10, seed: int = 42) -> dict:
    """Copy n raw test mammograms to golden/inputs and record what the bundle outputs (on CPU,
    float32). The MII inference service must reproduce these outputs (test cases TC-08, TC-09)."""
    import hashlib, shutil
    gdir = os.path.join(bundle_dir, "golden", "inputs")
    if os.path.isdir(os.path.dirname(gdir)):
        shutil.rmtree(os.path.dirname(gdir))
    os.makedirs(gdir)
    pos = test_df[test_df.label == 1].sample(min(n // 2, int((test_df.label == 1).sum())), random_state=seed)
    neg = test_df[test_df.label == 0].sample(min(n - len(pos), int((test_df.label == 0).sum())), random_state=seed)
    predictor = CDSSPredictor(bundle_dir, device="cpu")
    cases = []
    for i, r in enumerate(pd.concat([pos, neg]).itertuples()):
        name = f"{i + 1:02d}_{os.path.basename(r.path)}"
        shutil.copy(r.path, os.path.join(gdir, name))
        g = predictor.preprocess(os.path.join(gdir, name))
        res = predictor.predict(os.path.join(gdir, name), with_heatmap=True, canvas=g)
        cases.append({"file": f"inputs/{name}", "image_id": r.image_id, "true_label": int(r.label),
                      "probability_malignant": res["probability_malignant"], "risk_tier": res["risk_tier"],
                      "preprocessed_sha256": hashlib.sha256(np.ascontiguousarray(g).tobytes()).hexdigest(),
                      "heatmap": C.heatmap_signature(res["heatmap"])})
    golden = {"model_version": predictor.meta["version"], "cases": cases}
    with open(os.path.join(bundle_dir, "golden", "expected.json"), "w") as f:
        json.dump(golden, f, indent=1)
    return golden


def check_golden(bundle_dir: str, atol: float = 1e-4) -> pd.DataFrame:
    with open(os.path.join(bundle_dir, "golden", "expected.json")) as f:
        golden = json.load(f)
    predictor = CDSSPredictor(bundle_dir, device="cpu")
    th = predictor.meta["thresholds"]
    rows = []
    for c in golden["cases"]:
        res = predictor.predict(os.path.join(bundle_dir, "golden", c["file"]), with_heatmap=False)
        diff = abs(res["probability_malignant"] - c["probability_malignant"])
        near = min(abs(c["probability_malignant"] - th["t_low"]), abs(c["probability_malignant"] - th["t_high"])) <= atol
        ok_tier = res["risk_tier"] == c["risk_tier"] or near
        rows.append({"file": c["file"], "expected": c["probability_malignant"], "got": res["probability_malignant"],
                     "abs_diff": diff, "tier_ok": ok_tier, "passed": diff <= atol and ok_tier})
    return pd.DataFrame(rows)


def build_model_card(meta: dict, art: dict, result_dir: str, train_df: pd.DataFrame, cfg: dict) -> dict:
    """Model card (Mitchell et al., 2019) shown on the MII model-card screen (FR-25)."""
    th = meta["thresholds"]
    internal = C.compute_metrics(art["y_test"], art["test_prob"])
    auc, lo, hi = C.bootstrap_auc_ci(art["y_test"], art["test_prob"], seed=cfg["SEED"])
    tiers = C.tier_table(art["y_test"], art["test_prob"], th)
    ext = []
    p = os.path.join(result_dir, "external_validation.csv")
    if os.path.exists(p):
        ext = pd.read_csv(p).to_dict("records")

    def clean(d):
        return {k: (round(float(v), 4) if isinstance(v, (float, np.floating, int, np.integer)) and not isinstance(v, bool) else v)
                for k, v in d.items()}
    return {
        "name": "MII (Mammographic Implicit Insight) risk-triage model",
        "version": meta["version"],
        "intended_use": "Decision support for ordering screening mammograms by reading priority. Not a diagnosis; every case is read by a radiologist.",
        "training_data": {"dataset": meta["training_dataset"], "images": int(len(train_df)),
                          "patients": int(train_df["patient_id"].nunique()),
                          "malignant_rate": round(float(train_df["label"].mean()), 4),
                          "split": "patient-level; official CBIS-DDSM test patients held out; 15% of training patients held out for thresholds"},
        "method": {"encoders": {a: meta["encoders"][a]["source"] for a in meta["encoder_order"]},
                   "encoders_frozen": True,
                   "feature_selection": f"BWM-MCDM (Abellana & Lao 2023), {meta['bwm']['scale']} scale, cut-off '{meta['bwm']['rule']}' chosen by cross-validation on training patients",
                   "features_kept": {a: len(v) for a, v in meta["selected"].items()},
                   "classifier": "Dense 128 -> Dropout .5 -> Dense 64 -> Dropout .3 -> sigmoid (ICIIBMS head)",
                   "explanation": "Grad-CAM of the final output on each encoder's last convolutional map, fused by permutation contribution"},
        "thresholds": {k: round(float(v), 4) for k, v in th.items()},
        "internal_test": dict(clean(internal), ROC_AUC_95CI=[round(lo, 4), round(hi, 4)]),
        "triage_on_internal_test": {t: clean(r) for t, r in tiers.to_dict("index").items()},
        "external_validation": [clean(r) for r in ext],
        "limitations": [
            "Trained on digitised film (CBIS-DDSM); digital mammograms may behave differently (see external validation).",
            "INbreast labels are BI-RADS based (4-6 = positive), not biopsy results.",
            "Not validated on Filipino screening populations.",
            "Breast-level score only; it does not outline lesions.",
            "Heat-maps show where the model looked, not proof of a finding.",
            "Research prototype; not a cleared medical device.",
        ],
        "library_versions": {k: v for k, v in library_versions().items() if k != "device"},
        "created": time.strftime("%Y-%m-%d"),
    }
