"""
mii_core.py -- framework-free functions shared by the v3 notebooks and the MII app.

v3 pipeline (frozen mammography foundation models + BWM-MCDM):
  10-Encoders-Setup                  download / export the frozen encoders, CPU speed check
  11-Feature-Extraction              pre-process once, extract pooled features per encoder
  12-Feature-Selection-Classification  BWM-MCDM (relative scale) vs MI vs Naive, MLP classifier
  13-Explainability-and-Triage       thresholds on calibration patients, Grad-CAM, bundle
  14-Package-Model-for-MII           model card, golden set, checksums, release zip

This module needs only numpy / pandas / OpenCV / scikit-learn / SciPy, so the app's inference
service can import it without TensorFlow. Everything that needs PyTorch lives in mii_fm.py.

The image readers and the breast mask below are copied unchanged from cdss_utils.py (v2.3),
so v2 and v3 pre-process the raw files the same way.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import time
from collections import OrderedDict

import cv2
import numpy as np
import pandas as pd

from sklearn.metrics import (accuracy_score, precision_score, recall_score, f1_score,
                             roc_auc_score, matthews_corrcoef, cohen_kappa_score,
                             confusion_matrix, average_precision_score)
from sklearn.feature_selection import mutual_info_classif
from sklearn.model_selection import GroupShuffleSplit

TARGET_NAMES = ["B", "M"]


# ===========================================================================
# 0. Reproducibility
# ===========================================================================
def set_seeds(seed: int = 42):
    os.environ["PYTHONHASHSEED"] = str(seed)
    random.seed(seed)
    np.random.seed(seed)


# ===========================================================================
# 1. Reading and pre-processing mammograms (readers and mask as in cdss_utils v2.3)
# ===========================================================================
def read_mammogram(path: str) -> np.ndarray:
    """Return an 8-bit grayscale image from DICOM, PNG, JPG or PGM (explicit min-max stretch)."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".dcm", ".dicom"):
        import pydicom
        ds = pydicom.dcmread(path)
        img = ds.pixel_array.astype(np.float32)
        try:
            from pydicom.pixel_data_handlers.util import apply_voi_lut
            img = apply_voi_lut(ds.pixel_array, ds).astype(np.float32)
        except Exception:
            pass
        if getattr(ds, "PhotometricInterpretation", "") == "MONOCHROME1":
            img = img.max() - img
        img -= img.min()
        return (img / max(img.max(), 1e-6) * 255.0).astype(np.uint8)
    img = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise FileNotFoundError(f"Could not read image: {path}")
    img = img.astype(np.float32)
    img -= img.min()
    return (img / max(img.max(), 1e-6) * 255.0).astype(np.uint8)


def crop_breast_region(img: np.ndarray) -> np.ndarray:
    """Largest bright connected region (Otsu); everything outside its contour is set to 0,
    then the image is cropped to that region's bounding box."""
    blur = cv2.GaussianBlur(img, (5, 5), 0)
    _, mask = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return img
    largest = max(contours, key=cv2.contourArea)
    x, y, w, h = cv2.boundingRect(largest)
    if w * h < 0.05 * img.shape[0] * img.shape[1]:
        return img
    contour_mask = np.zeros_like(img)
    cv2.drawContours(contour_mask, [largest], -1, 255, thickness=cv2.FILLED)
    masked = cv2.bitwise_and(img, contour_mask)
    return masked[y:y + h, x:x + w]


def orient_left(img: np.ndarray) -> np.ndarray:
    """Flip horizontally so the chest wall is always on the left side."""
    half = img.shape[1] // 2
    return img if img[:, :half].sum() >= img[:, half:].sum() else cv2.flip(img, 1)


def fm_preprocess(img: np.ndarray, pp: dict) -> np.ndarray:
    """v3 'canvas': breast mask + crop -> orient -> (optional CLAHE) -> resize to FM_IMG_H x FM_IMG_W.
    Portrait 1520 x 912 without padding to a square, because that is the shape the Mammo-CLIP
    encoders were pre-trained on (Ghosh et al., 2024). Returns uint8 (H, W)."""
    if pp.get("CROP_BREAST", True):
        img = crop_breast_region(img)
    if pp.get("ORIENT_LEFT", True):
        img = orient_left(img)
    if pp.get("APPLY_CLAHE", False):
        clahe = cv2.createCLAHE(clipLimit=pp.get("CLAHE_CLIP", 2.0), tileGridSize=(pp.get("CLAHE_TILE", 8),) * 2)
        img = clahe.apply(img)
    return cv2.resize(img, (int(pp["FM_IMG_W"]), int(pp["FM_IMG_H"])), interpolation=cv2.INTER_AREA)


def preprocess_file(path: str, pp: dict) -> np.ndarray:
    return fm_preprocess(read_mammogram(path), pp)


def cache_canvases(df: pd.DataFrame, cache_root: str, pp: dict, overwrite: bool = False) -> pd.DataFrame:
    """Pre-process every image once and save it as PNG; adds an 'fm_png' column.
    cache_root/<dataset>/fm_<H>x<W>/<image_id>.png (separate from the v2 224 x 224 cache)."""
    tag = f"fm_{int(pp['FM_IMG_H'])}x{int(pp['FM_IMG_W'])}" + ("_clahe" if pp.get("APPLY_CLAHE") else "")
    out_dir = os.path.join(cache_root, str(df["dataset"].iloc[0]), tag)
    os.makedirs(out_dir, exist_ok=True)
    pngs, t0 = [], time.time()
    for i, r in enumerate(df.itertuples()):
        dst = os.path.join(out_dir, f"{r.image_id}.png")
        if overwrite or not os.path.exists(dst):
            cv2.imwrite(dst, preprocess_file(r.path, pp))
        pngs.append(dst)
        if (i + 1) % 250 == 0:
            print(f"  cached {i + 1}/{len(df)} images ({time.time() - t0:.0f}s)")
    df = df.copy()
    df["fm_png"] = pngs
    return df


# ===========================================================================
# 2. Manifest helpers (only needed for the smoke test; real runs use 00a's manifests)
# ===========================================================================
MANIFEST_COLUMNS = ["image_id", "patient_id", "path", "label", "dataset",
                    "laterality", "view", "split", "note"]


def _finish(df: pd.DataFrame, name: str) -> pd.DataFrame:
    df = df.copy()
    df["dataset"] = name
    for c in MANIFEST_COLUMNS:
        if c not in df.columns:
            df[c] = ""
    df["label"] = df["label"].astype(int)
    return df[MANIFEST_COLUMNS].reset_index(drop=True)


def make_synthetic_dataset(root: str, n_patients: int = 60, size: int = 256, seed: int = 42) -> pd.DataFrame:
    """Tiny fake 'mammograms' (bright blob = malignant) used ONLY for the smoke test (same as v2.3)."""
    rng = np.random.default_rng(seed)
    os.makedirs(root, exist_ok=True)
    rows = []
    for p in range(n_patients):
        malignant_patient = rng.random() < 0.35
        for side in ("L", "R"):
            img = np.zeros((size, size), np.uint8)
            cv2.ellipse(img, (0, size // 2), (int(size * .75), int(size * .45)), 0, -90, 90, 110, -1)
            img = np.clip(img + rng.normal(0, 18, img.shape) * (img > 0), 0, 255).astype(np.uint8)
            label = int(malignant_patient and side == "L")
            if label:
                c = (int(rng.integers(60, 140)), int(rng.integers(80, 180)))
                cv2.circle(img, c, int(rng.integers(10, 20)), 230, -1)
                for _ in range(10):
                    a = rng.random() * 2 * np.pi
                    cv2.line(img, c, (int(c[0] + 35 * np.cos(a)), int(c[1] + 35 * np.sin(a))), 210, 2)
            path = os.path.join(root, f"syn_{p:03d}_{side}.png")
            cv2.imwrite(path, img)
            rows.append({"image_id": f"syn_{p:03d}_{side}", "patient_id": f"SYN_{p:03d}",
                         "path": path, "label": label, "laterality": side, "view": "CC",
                         "split": "", "note": "synthetic"})
    return _finish(pd.DataFrame(rows), "SYNTHETIC")


def assign_patient_split(df: pd.DataFrame, test_size: float, seed: int) -> pd.DataFrame:
    df = df.copy()
    if (df["split"] != "").all():
        return df
    gss = GroupShuffleSplit(n_splits=1, test_size=test_size, random_state=seed)
    tr, te = next(gss.split(df, df["label"], groups=df["patient_id"]))
    df.loc[df.index[tr], "split"] = "train"
    df.loc[df.index[te], "split"] = "test"
    return df


def assign_calibration_split(df: pd.DataFrame, calib_size: float, seed: int) -> pd.DataFrame:
    df = df.copy()
    if calib_size <= 0 or (df["split"] == "calib").any():
        return df
    tr = df[df["split"] == "train"]
    gss = GroupShuffleSplit(n_splits=1, test_size=calib_size, random_state=seed)
    _, ca = next(gss.split(tr, tr["label"], groups=tr["patient_id"]))
    df.loc[tr.index[ca], "split"] = "calib"
    return df


def load_splits(manifest_path: str):
    """train / calib / test frames from a 00a manifest, with the patient-disjointness checks."""
    m = pd.read_csv(manifest_path, keep_default_na=False)
    m["label"] = m["label"].astype(int)
    parts = {s: m[m["split"] == s].reset_index(drop=True) for s in ("train", "calib", "test")}
    ids = {s: set(d["patient_id"]) for s, d in parts.items()}
    for a, b in (("train", "test"), ("train", "calib"), ("calib", "test")):
        assert ids[a].isdisjoint(ids[b]), f"patient leakage between {a} and {b}!"
    return parts


# ===========================================================================
# 3. Metrics
# ===========================================================================
def compute_metrics(y_true, prob, threshold: float = 0.5) -> dict:
    """Same metrics as ICIIBMS (weighted P/R/F1, ROC-AUC, MCC, kappa) + sensitivity/specificity/PR-AUC."""
    y_true = np.asarray(y_true).astype(int).ravel()
    prob = np.asarray(prob).astype(float).ravel()
    pred = (prob > threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, pred, labels=[0, 1]).ravel()
    two = len(np.unique(y_true)) == 2
    return OrderedDict(
        Accuracy=accuracy_score(y_true, pred),
        Precision=precision_score(y_true, pred, average="weighted", zero_division=0),
        Recall=recall_score(y_true, pred, average="weighted", zero_division=0),
        F1=f1_score(y_true, pred, average="weighted", zero_division=0),
        ROC_AUC=roc_auc_score(y_true, prob) if two else np.nan,
        MCC=matthews_corrcoef(y_true, pred),
        Kappa=cohen_kappa_score(y_true, pred),
        Sensitivity=tp / max(tp + fn, 1),
        Specificity=tn / max(tn + fp, 1),
        PR_AUC=average_precision_score(y_true, prob) if two else np.nan,
    )


def print_metrics(m: dict, title: str = ""):
    if title:
        print(f"\n{title}")
    for k, v in m.items():
        print(f"{k}: {np.round(v, 4) if isinstance(v, (int, float, np.number)) else v}")


def bootstrap_auc_ci(y_true, prob, n: int = 2000, seed: int = 42, alpha: float = 0.05):
    """Percentile bootstrap 95% CI of the ROC-AUC (images resampled with replacement)."""
    y_true, prob = np.asarray(y_true).astype(int), np.asarray(prob, float)
    rng = np.random.default_rng(seed)
    aucs = []
    for _ in range(n):
        i = rng.integers(0, len(y_true), len(y_true))
        if len(np.unique(y_true[i])) == 2:
            aucs.append(roc_auc_score(y_true[i], prob[i]))
    lo, hi = np.quantile(aucs, [alpha / 2, 1 - alpha / 2])
    return float(roc_auc_score(y_true, prob)), float(lo), float(hi)


def summarize_folds(folds: pd.DataFrame, name: str) -> dict:
    cols = ["Time_s", "Accuracy", "Precision", "Recall", "F1", "ROC_AUC", "MCC", "Kappa",
            "Sensitivity", "Specificity", "PR_AUC"]
    row = {"Model": name}
    for c in cols:
        if c in folds:
            row[c] = folds[c].mean()
            row[c + "_SD"] = folds[c].std(ddof=1) if len(folds) > 1 else 0.0
    return row


def plot_confusion(y_true, prob, title="Confusion Matrix", threshold=0.5, ax=None):
    import matplotlib.pyplot as plt
    import seaborn as sns
    cm = confusion_matrix(np.asarray(y_true).astype(int), (np.asarray(prob) > threshold).astype(int), labels=[0, 1])
    if ax is None:
        plt.figure(figsize=(6, 5))
        ax = plt.gca()
    sns.heatmap(cm, annot=True, fmt="d", cmap="Blues", cbar=False,
                xticklabels=TARGET_NAMES, yticklabels=TARGET_NAMES, annot_kws={"size": 14}, ax=ax)
    ax.set_xlabel("Predicted labels"); ax.set_ylabel("True labels"); ax.set_title(title)
    return ax


# ===========================================================================
# 4. Feature selection: zero variance, BWM-MCDM, MI
# ===========================================================================
def zero_variance_mask(train_features: np.ndarray, cv_tol: float = 0.0) -> np.ndarray:
    """ICIIBMS remove_zero(): keep columns whose std != 0 -- computed on TRAINING data only.
    cv_tol > 0 (v3) also drops near-constant columns whose coefficient of variation std/|mean| is
    below cv_tol: standardising such a column turns float32 rounding (~1e-7 of the value) into
    differences of ~1e-7 / cv_tol, so GPU and CPU could score the same image differently. The
    test is scale-free, so it does not depend on how large an encoder's features happen to be."""
    X = np.asarray(train_features, np.float64)
    sd = X.std(axis=0)
    return (sd > 0) & (sd > cv_tol * np.abs(X.mean(axis=0)))


BWM_SCALE = [(0.2, 1, "Very Weak"), (0.4, 3, "Weak"), (0.6, 5, "Fair"),
             (0.8, 7, "Strong"), (np.inf, 9, "Very Strong")]  # Table I of ICIIBMS


def step_1_correlations(features: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Step 1: point-biserial correlation of every feature with the binary label."""
    y = np.asarray(y, float)
    f = features - features.mean(axis=0)
    yc = y - y.mean()
    denom = np.sqrt((f ** 2).sum(axis=0) * (yc ** 2).sum())
    return np.divide(f.T @ yc, denom, out=np.zeros(features.shape[1]), where=denom > 0)


def step_2_best_worst(R: np.ndarray):
    """Step 2: best = largest |r|, worst = smallest |r|."""
    a = np.abs(R)
    return int(np.argmax(a)), int(np.argmin(a))


def phi(distance) -> np.ndarray:
    """Step 4 mapping (Table I): distance -> BWM rating 1/3/5/7/9 (vectorised)."""
    d = np.abs(np.asarray(distance, float))
    out = np.full(d.shape, 9.0)
    for upper, rating, _ in reversed(BWM_SCALE[:-1]):
        out[d < upper] = rating
    return out


def step_3_4_comparison_vectors(R: np.ndarray, cB: int, cW: int, use_abs: bool = True, scale: str = "relative"):
    """Steps 3-4: Best-to-Others (aB) and Others-to-Worst (aW).

    scale='absolute' : Table I applied to the raw correlation distance (ICIIBMS). When every
                       |r| is below 0.2 -- typical for features of models that never saw the
                       training labels -- every distance falls in the first bin, every rating is 1,
                       the weights come out equal and the mean threshold keeps almost everything
                       (v2.3 result: 2,541 of 2,578 features).
    scale='relative' : the distance is divided by the best-to-worst spread |r_B| - |r_W| before
                       Table I, so the best-vs-worst comparison is always 9 (the usual BWM anchor)
                       and the 1/3/5/7/9 ratings spread across the observed range. Same ratings,
                       same LP; only the unit of distance changes. Uses |r| (relevance = strength).
    """
    if scale == "relative":
        use_abs = True
    r = np.abs(R) if use_abs else np.asarray(R, float)
    dB, dW = r[cB] - r, r - r[cW]
    if scale == "relative":
        span = abs(r[cB] - r[cW])
        span = span if span > 0 else 1.0
        dB, dW = dB / span, dW / span
    return phi(dB), phi(dW)


def _bwm_matrix(aB, aW, cB, cW, formulation):
    """Sparse inequality rows 'row . w - xi <= 0' of the BWM LP (4 rows per feature)."""
    from scipy import sparse
    n = len(aB)
    rows, cols, vals = [], [], []
    k = 0
    def add(entries):
        nonlocal k
        for c, v in entries:
            rows.append(k); cols.append(c); vals.append(v)
        rows.append(k); cols.append(n); vals.append(-1.0)   # - xi
        k += 1
    for j in range(n):
        add([(cB, 1.0), (j, -aB[j])])                                   # w_B - a_Bj w_j
        add([(cB, -1.0), (j, aB[j])] if formulation == "linear" else [(j, 1.0), (cB, -1.0 / aB[j])])
        add([(j, 1.0), (cW, -aW[j])])                                   # w_j - a_jW w_W
        add([(j, -1.0), (cW, aW[j])] if formulation == "linear" else [(cW, 1.0), (j, -1.0 / aW[j])])
    A = sparse.coo_matrix((vals, (rows, cols)), shape=(k, n + 1)).tocsr()
    A.sum_duplicates()  # j == cB or j == cW put two entries on one cell
    return A


def step_5_bwm_weights(aB, aW, cB, cW, formulation: str = "iciibms"):
    """Step 5: optimal weights w* and consistency xi* by linear programming (HiGHS).
    'iciibms' = the constraint set of the ICIIBMS notebook; 'linear' = Rezaei (2016) linear BWM."""
    from scipy.optimize import linprog
    n = len(aB)
    if n == 1:
        return np.array([1.0]), 0.0
    A_ub = _bwm_matrix(aB, aW, cB, cW, formulation)
    A_eq = np.hstack([np.ones((1, n)), np.zeros((1, 1))])
    c = np.zeros(n + 1); c[-1] = 1.0
    res = linprog(c, A_ub=A_ub, b_ub=np.zeros(A_ub.shape[0]), A_eq=A_eq, b_eq=[1.0],
                  bounds=[(0, None)] * (n + 1), method="highs")
    if not res.success:
        raise RuntimeError(f"BWM LP failed: {res.message}")
    return res.x[:n], float(res.x[-1])


def step_6_select(w_star: np.ndarray, threshold="mean"):
    """Step 6: rank by weight and keep features with weight >= threshold (ICIIBMS: the mean)."""
    t = float(np.mean(w_star)) if threshold == "mean" else float(threshold)
    keep = np.where(w_star >= t - 1e-12)[0]
    order = np.argsort(w_star)[::-1]
    return keep, order, t


def bwm_feature_selection(train_features, y_train, formulation="iciibms", threshold="mean",
                          scale="relative", use_abs=None):
    """Steps 1-6 for one encoder's feature matrix (training data only)."""
    if use_abs is None:
        use_abs = scale == "relative" or formulation == "linear"
    R = step_1_correlations(train_features, y_train)
    cB, cW = step_2_best_worst(R)
    aB, aW = step_3_4_comparison_vectors(R, cB, cW, use_abs, scale)
    w, xi = step_5_bwm_weights(aB, aW, cB, cW, formulation)
    keep, order, t = step_6_select(w, threshold)
    return {"R": R, "cB": cB, "cW": cW, "aB": aB, "aW": aW, "weights": w, "xi": xi,
            "threshold": t, "selected": keep, "ranking": order, "scale": scale}


def bwm_ranking(res: dict) -> np.ndarray:
    """Features ordered by BWM weight (ties, common because ratings are discrete, broken by |r|)."""
    return np.lexsort((-np.abs(res["R"]), -res["weights"]))


def bwm_cut(res: dict, rule) -> np.ndarray:
    """Apply a Step-6 cut-off to one BWM result and return the kept column indices (sorted).
    rule: 'mean' (ICIIBMS) | 'mean+sd' | an int k (top-k by weight)."""
    w = res["weights"]
    if rule == "mean":
        keep = np.where(w >= w.mean() - 1e-12)[0]
    elif rule == "mean+sd":
        keep = np.where(w >= w.mean() + w.std() - 1e-12)[0]
        if len(keep) == 0:
            keep = bwm_ranking(res)[:1]
    else:
        keep = bwm_ranking(res)[:int(rule)]
    return np.sort(keep)


def smallest_within_tolerance(table: pd.DataFrame, score="CV_AUC", size="N_features", tol=0.01) -> str:
    """Pick the cut-off with the fewest features whose cross-validated AUC is within `tol` of the
    best one (training data only; the test set plays no part)."""
    best = table[score].max()
    ok = table[table[score] >= best - tol].sort_values([size, score], ascending=[True, False])
    return ok.index[0]


def mi_feature_selection(train_features, y_train, threshold=0.01, seed=42):
    """Mutual-information filter (Jafari & Karami, 2023), threshold 0.01 as in ICIIBMS."""
    scores = mutual_info_classif(train_features, y_train, random_state=seed)
    return {"scores": scores, "selected": np.where(scores > threshold)[0], "threshold": threshold}


def plot_correlation_frequency(R, title):
    """ICIIBMS plot_frequency(): count of correlations per range."""
    import matplotlib.pyplot as plt
    bins = [-1, -0.6, -0.2, 0.2, 0.6, 1]
    labels = ["(-1,-0.6)", "(-0.6,-0.2)", "(-0.2,0.2)", "(0.2,0.6)", "(0.6,1)"]
    freq, _ = np.histogram(R, bins=bins)
    plt.figure(figsize=(6, 3.5))
    plt.bar(labels, freq, color="#3a6ea5")
    plt.title(title); plt.xlabel("Correlation range"); plt.ylabel("Frequency")
    plt.xticks(rotation=-30); plt.tight_layout()
    return pd.DataFrame({"Frequency": freq}, index=labels)


# ===========================================================================
# 5. Statistics and tables
# ===========================================================================
def friedman_nemenyi(summary: pd.DataFrame, methods, metrics=("Accuracy", "Precision", "Recall", "F1", "ROC_AUC", "MCC")):
    """ICIIBMS Table VI/VII: Friedman test (metrics = blocks, methods = treatments) + Nemenyi."""
    from scipy.stats import friedmanchisquare
    data = np.array([[summary.loc[m, k] for m in methods] for k in metrics])
    stat, p = friedmanchisquare(*data.T)
    n, k = data.shape
    out = {"chi2": stat, "p_value": p, "kendall_W": stat / (n * (k - 1)), "data": data}
    try:
        import scikit_posthocs as sp
        out["nemenyi"] = sp.posthoc_nemenyi_friedman(pd.DataFrame(data, columns=list(methods)))
    except Exception as e:
        out["nemenyi"] = pd.DataFrame({"error": [str(e)]})
    return out


def results_to_latex(df: pd.DataFrame, path: str, caption: str, label: str,
                     cols=("Accuracy", "F1", "ROC_AUC", "MCC", "Sensitivity", "Specificity")):
    lines = [r"\begin{table}[H]", r"\centering\small", f"\\caption{{{caption}}}", f"\\label{{{label}}}",
             r"\begin{tabular}{l" + "c" * (len(cols) + 1) + "}", r"\toprule",
             "Model & Features & " + " & ".join(c.replace("_", "-") for c in cols) + r" \\", r"\midrule"]
    for _, r in df.iterrows():
        cells = []
        for c in cols:
            sd = r.get(c + "_SD", np.nan)
            cells.append(f"{r[c]:.4f}" + (f" $\\pm$ {sd:.4f}" if pd.notna(sd) else ""))
        nf = int(r["N_features"]) if "N_features" in r and pd.notna(r["N_features"]) else "--"
        lines.append(f"{r['Model']} & {nf} & " + " & ".join(cells) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}"]
    with open(path, "w") as f:
        f.write("\n".join(lines))
    return path


# ===========================================================================
# 6. Triage tiers and heat-map helpers
# ===========================================================================
def triage_thresholds(y_true, prob, target_sens=0.95, target_spec=0.90):
    """t_low : highest threshold that still flags >= target_sens of cancers (Low tier = below it).
    t_high: lowest threshold whose benign false-alarm rate <= 1 - target_spec (High tier = above it)."""
    y_true, prob = np.asarray(y_true).astype(int), np.asarray(prob, float)
    pos, neg = np.sort(prob[y_true == 1]), np.sort(prob[y_true == 0])
    t_low = float(np.quantile(pos, 1 - target_sens)) if len(pos) else 0.5
    t_high = float(np.quantile(neg, target_spec)) if len(neg) else 0.5
    if t_high < t_low:
        t_high = t_low
    return {"t_low": t_low, "t_high": t_high}


def assign_tier(prob, th):
    prob = np.asarray(prob, float)
    return np.where(prob >= th["t_high"], "High", np.where(prob >= th["t_low"], "Intermediate", "Low"))


def tier_table(y_true, prob, th) -> pd.DataFrame:
    t = assign_tier(prob, th)
    df = pd.DataFrame({"tier": t, "y": np.asarray(y_true).astype(int)})
    out = df.groupby("tier").agg(cases=("y", "size"), malignant=("y", "sum"))
    out["malignancy_rate"] = out["malignant"] / out["cases"]
    out["share_of_all_cancers"] = out["malignant"] / max(df["y"].sum(), 1)
    return out.reindex(["High", "Intermediate", "Low"]).fillna(0)


def fuse_cams(cams: dict, contributions: dict) -> np.ndarray:
    """Weighted average of per-encoder Grad-CAMs; weight = that encoder's contribution to the final
    classifier (AUC drop when its feature block is permuted, floored at 0)."""
    wts = {k: max(float(contributions.get(k, 0.0)), 0.0) for k in cams}
    if sum(wts.values()) == 0:
        wts = {k: 1.0 for k in cams}
    fused = sum(wts[k] * cams[k] for k in cams) / sum(wts.values())
    return fused / fused.max() if fused.max() > 0 else fused


def overlay(gray: np.ndarray, cam: np.ndarray, alpha: float = 0.4) -> np.ndarray:
    heat = cv2.applyColorMap((np.clip(cam, 0, 1) * 255).astype(np.uint8), cv2.COLORMAP_JET)
    base = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    return cv2.addWeighted(base, 1 - alpha, heat, alpha, 0)


def heatmap_signature(cam: np.ndarray) -> dict:
    """Small numeric fingerprint of a heat-map, so the app can check its Grad-CAM matches."""
    cam = np.asarray(cam, dtype=np.float64)
    r, c = np.unravel_index(cam.argmax(), cam.shape)
    return {"mean": round(float(cam.mean()), 6), "max_row": int(r), "max_col": int(c)}


# ===========================================================================
# 7. Bundle integrity
# ===========================================================================
def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_checksums(bundle_dir: str) -> dict:
    sums = {}
    for root, _, files in os.walk(bundle_dir):
        for fn in sorted(files):
            p = os.path.join(root, fn)
            rel = os.path.relpath(p, bundle_dir)
            if rel != "checksums.json":
                sums[rel] = sha256(p)
    with open(os.path.join(bundle_dir, "checksums.json"), "w") as f:
        json.dump(sums, f, indent=1, sort_keys=True)
    return sums


def verify_checksums(bundle_dir: str) -> list:
    with open(os.path.join(bundle_dir, "checksums.json")) as f:
        sums = json.load(f)
    return [rel for rel, h in sums.items()
            if not os.path.exists(os.path.join(bundle_dir, rel)) or sha256(os.path.join(bundle_dir, rel)) != h]


# ===========================================================================
# 8. v4: canvases with masks, breast-level pooling, lesion tables
# ===========================================================================
def breast_crop_box(img: np.ndarray):
    """crop_breast_region() that also returns the breast mask and the crop box, so lesion masks
    can be cropped the same way. Returns (masked crop, breast mask crop (uint8 0/255), (x, y, w, h))."""
    H, W = img.shape[:2]
    blur = cv2.GaussianBlur(img, (5, 5), 0)
    _, mask = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    full = (img, np.full(img.shape, 255, np.uint8), (0, 0, W, H))
    if not contours:
        return full
    largest = max(contours, key=cv2.contourArea)
    x, y, w, h = cv2.boundingRect(largest)
    if w * h < 0.05 * H * W:
        return full
    cm = np.zeros_like(img)
    cv2.drawContours(cm, [largest], -1, 255, thickness=cv2.FILLED)
    return cv2.bitwise_and(img, cm)[y:y + h, x:x + w], cm[y:y + h, x:x + w], (x, y, w, h)


def canvas_with_masks(img: np.ndarray, pp: dict, lesions=None):
    """v4 canvas: breast mask + crop -> orient (chest wall left) -> optional CLAHE -> resize to
    IMG_H x IMG_W (portrait 1152 x 896, as in Petrini & Kim). Lesion masks (same size as the raw
    image) go through exactly the same crop / flip / resize. Returns (canvas uint8, breast mask bool,
    list of lesion masks bool)."""
    lesions = [] if lesions is None else list(lesions)
    lesions = [cv2.resize(m, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_NEAREST)
               if m.shape[:2] != img.shape[:2] else m for m in lesions]
    if pp.get("CROP_BREAST", True):
        crop, bmask, (x, y, w, h) = breast_crop_box(img)
        lesions = [m[y:y + h, x:x + w] for m in lesions]
    else:
        crop, bmask = img, np.full(img.shape, 255, np.uint8)
    if pp.get("ORIENT_LEFT", True):
        half = crop.shape[1] // 2
        if crop[:, :half].sum() < crop[:, half:].sum():
            crop, bmask = cv2.flip(crop, 1), cv2.flip(bmask, 1)
            lesions = [cv2.flip(m, 1) for m in lesions]
    if pp.get("APPLY_CLAHE", False):
        crop = cv2.createCLAHE(clipLimit=pp.get("CLAHE_CLIP", 2.0), tileGridSize=(pp.get("CLAHE_TILE", 8),) * 2).apply(crop)
    size = (int(pp["IMG_W"]), int(pp["IMG_H"]))
    canvas = cv2.resize(crop, size, interpolation=cv2.INTER_AREA)
    bm = cv2.resize(bmask, size, interpolation=cv2.INTER_NEAREST) > 0
    les = [cv2.resize((m > 127).astype(np.uint8) * 255, size, interpolation=cv2.INTER_NEAREST) > 0 for m in lesions]
    return canvas, bm, les


def breast_id(df: pd.DataFrame) -> pd.Series:
    return df["patient_id"].astype(str) + "_" + df["laterality"].astype(str)


def breast_table(df: pd.DataFrame) -> pd.DataFrame:
    """One row per breast: label = max over its images (malignant if any view shows a malignant finding)."""
    d = df.assign(breast_id=breast_id(df), row=np.arange(len(df)))
    agg = d.groupby("breast_id", sort=False).agg(patient_id=("patient_id", "first"), laterality=("laterality", "first"),
                                                label=("label", "max"), rows=("row", list),
                                                views=("view", lambda s: "+".join(sorted(map(str, s)))))
    agg["n_views"] = agg["rows"].map(len)
    if "note" in d:
        agg["note"] = d.groupby("breast_id", sort=False)["note"].agg(lambda s: "+".join(sorted(set("+".join(s).split("+")) - {""})))
    return agg.reset_index()


def pool_views(F: np.ndarray, breasts: pd.DataFrame) -> np.ndarray:
    """Breast-level features from image-level ones: [mean over views, max over views]. Symmetric in
    the views, so CC/MLO order does not matter, and a breast with one view gets mean = max."""
    out = np.empty((len(breasts), 2 * F.shape[1]), np.float32)
    for i, rows in enumerate(breasts["rows"]):
        v = F[np.asarray(rows, int)]
        out[i, :F.shape[1]] = v.mean(0)
        out[i, F.shape[1]:] = v.max(0)
    return out


def pool_view_probs(p: np.ndarray, breasts: pd.DataFrame) -> np.ndarray:
    return np.array([float(np.mean(p[np.asarray(r, int)])) for r in breasts["rows"]])


# ===========================================================================
# 9. v4: trust evidence -- calibration and heat-map localisation
# ===========================================================================
def _logit(p):
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def fit_platt(y, p) -> dict:
    """Platt scaling on the calibration patients: p_cal = sigmoid(a * logit(p) + b). Monotonic, so it
    never changes the ranking (AUC) or the tiers - only what the number means."""
    from sklearn.linear_model import LogisticRegression
    lr = LogisticRegression(C=1e6, max_iter=1000).fit(_logit(p)[:, None], np.asarray(y).astype(int))
    return {"a": float(lr.coef_[0, 0]), "b": float(lr.intercept_[0])}


def apply_platt(p, cal: dict | None):
    if not cal:
        return np.asarray(p, float)
    return 1 / (1 + np.exp(-(cal["a"] * _logit(p) + cal["b"])))


def calibration_report(y, p, bins: int = 10) -> tuple[pd.DataFrame, dict]:
    """Reliability table (equal-count bins) + Brier score and expected calibration error (ECE)."""
    from sklearn.metrics import brier_score_loss
    y, p = np.asarray(y).astype(int), np.asarray(p, float)
    q = np.unique(np.quantile(p, np.linspace(0, 1, bins + 1)))
    idx = np.clip(np.searchsorted(q, p, side="right") - 1, 0, len(q) - 2)
    rows = [{"bin": b, "n": int((idx == b).sum()), "mean_predicted": float(p[idx == b].mean()),
             "observed_malignant": float(y[idx == b].mean())} for b in range(len(q) - 1) if (idx == b).any()]
    t = pd.DataFrame(rows)
    ece = float((t["n"] * (t["mean_predicted"] - t["observed_malignant"]).abs()).sum() / len(y))
    return t, {"Brier": float(brier_score_loss(y, p)), "ECE": ece}


def cam_localisation(cam: np.ndarray, lesion: np.ndarray, breast: np.ndarray | None = None, tol_px: int = 0) -> dict:
    """How well a heat-map points at the radiologist's lesion outline.
    hit = the hottest pixel lies inside the (optionally dilated) outline ("pointing game");
    energy = share of the heat-map's mass inside the outline; baseline = the outline's share of the
    breast area (what a heat-map spread evenly over the breast would get)."""
    les = lesion.astype(bool)
    if tol_px > 0:
        les = cv2.dilate(les.astype(np.uint8), np.ones((2 * tol_px + 1,) * 2, np.uint8)) > 0
    area = breast.astype(bool) if breast is not None else np.ones_like(les)
    r, c = np.unravel_index(np.argmax(cam), cam.shape)
    tot = float(cam[area].sum())
    return {"hit": bool(les[r, c]), "energy": float(cam[les & area].sum() / tot) if tot > 0 else 0.0,
            "baseline": float((les & area).sum() / max(area.sum(), 1))}


# ===========================================================================
# 10. v4: CBIS-DDSM lesion outlines (ROI masks) from the Kaggle JPEG mirror
# ===========================================================================
LESION_CLASSES = {("MASS", 0): 1, ("MASS", 1): 2, ("CALCIFICATION", 0): 3, ("CALCIFICATION", 1): 4}
LESION_NAMES = ["background", "benign mass", "malignant mass", "benign calcification", "malignant calcification"]


def build_cbis_lesions(root: str, manifest: pd.DataFrame) -> pd.DataFrame:
    """One row per annotated lesion: the manifest image it belongs to, its class (1-4) and the candidate
    JPEG files of its ROI series. The mirror's dicom_info.csv sometimes swaps the 'ROI mask' and
    'cropped' descriptions, so every non-full-mammogram file of the series is kept as a candidate and
    load_roi_mask() picks the one that is a binary image of the mammogram's size."""
    csv_dir = os.path.join(root, "csv") if os.path.isdir(os.path.join(root, "csv")) else root
    frames = []
    for fn in ["mass_case_description_train_set.csv", "calc_case_description_train_set.csv",
               "mass_case_description_test_set.csv", "calc_case_description_test_set.csv"]:
        t = pd.read_csv(os.path.join(csv_dir, fn))
        t.columns = [c.strip().lower().replace("_", " ") for c in t.columns]
        frames.append(t)
    cases = pd.concat(frames, ignore_index=True)
    info = pd.read_csv(os.path.join(csv_dir, "dicom_info.csv"))
    cols = {c.lower(): c for c in info.columns}
    info = info[~info[cols["seriesdescription"]].astype(str).str.contains("full mammogram", case=False)]
    to_local = lambda p: os.path.join(root, "jpeg", str(p).split("jpeg/", 1)[-1])  # noqa: E731
    cand = info.groupby(info[cols["patientid"]].astype(str).str.strip())[cols["image_path"]].agg(lambda s: "|".join(map(to_local, s)))
    roi_col = [c for c in cases.columns if c.startswith("roi mask file path")][0]
    cases["roi_series"] = cases[roi_col].astype(str).str.split("/").str[0].str.strip()
    cases["roi_candidates"] = cases["roi_series"].map(cand)
    cases["laterality"] = cases["left or right breast"].str[0].str.upper()
    cases["view"] = cases["image view"].str.upper()
    cases["image_id"] = cases["patient id"] + "_" + cases["laterality"] + "_" + cases["view"]
    cases["malignant"] = (cases["pathology"].str.upper() == "MALIGNANT").astype(int)
    cases["type"] = cases["abnormality type"].str.upper().str.strip()
    cases["lesion_class"] = [LESION_CLASSES.get((t, m), 0) for t, m in zip(cases["type"], cases["malignant"])]
    dens = [c for c in cases.columns if "density" in c]
    cases["density"] = cases[dens].bfill(axis=1).iloc[:, 0] if dens else np.nan
    out = cases[cases["image_id"].isin(set(manifest["image_id"]))]
    n_missing = out["roi_candidates"].isna().sum()
    if n_missing:
        print(f"[CBIS-DDSM] {n_missing} lesions have no ROI file in this mirror and are skipped.")
    return out.dropna(subset=["roi_candidates"])[["image_id", "type", "malignant", "lesion_class", "density",
                                                   "roi_series", "roi_candidates"]].reset_index(drop=True)


def load_roi_mask(candidates: str, full_shape) -> np.ndarray | None:
    """Pick the binary, mammogram-sized image among a lesion's candidate files."""
    best, best_score = None, -1.0
    for p in str(candidates).split("|"):
        m = cv2.imread(p, cv2.IMREAD_GRAYSCALE)
        if m is None:
            continue
        size_match = 1.0 - abs(m.shape[0] * m.shape[1] / (full_shape[0] * full_shape[1]) - 1.0)
        binary = float(np.mean((m < 20) | (m > 235)))
        score = size_match + binary
        if size_match > 0.9 and binary > 0.98 and score > best_score:
            best, best_score = m, score
    return best
