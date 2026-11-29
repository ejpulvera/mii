"""
cdss_utils.py -- shared functions for the Breast Cancer Risk-Triage CDSS notebooks.

Pipeline (same three stages as Pulvera & Lao, ICIIBMS 2024, plus a fourth CDSS stage):
  Stage 1  Transfer learning of 8 ImageNet CNNs        -> 00-Transfer-Learning.ipynb
  Stage 2  Feature extraction + zero-variance removal   -> 01-Feature-Extraction.ipynb
           Feature selection (BWM-MCDM vs MI) + fusion
  Stage 3  Neural-network classification + statistics   -> 02-Feature-Selection-Classification.ipynb
  Stage 4  Grad-CAM explainability, triage tiers, bundle -> 03-Explainability-and-Triage.ipynb

Changes from the ICIIBMS notebooks (each one closes a source of optimistic bias):
  * Split by PATIENT before augmentation, so rotated copies of one mammogram never
    land in both the training and test sets.
  * Zero-variance removal, BWM-MCDM and MI are fitted on the training set only.
  * Each architecture's own ImageNet normalization is applied inside the model.
  * Every cross-validation fold starts from freshly initialised weights.
  * Class weights compensate for the benign/malignant imbalance.

Works with TensorFlow 2.9-2.15 (Keras 2) and TensorFlow 2.16+ (Keras 3).
"""
from __future__ import annotations

import gc
import glob
import json
import math
import os
import random
import time
from collections import OrderedDict

import cv2
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns

import tensorflow as tf
from tensorflow import keras
from tensorflow.keras import layers

from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from sklearn.preprocessing import StandardScaler
from sklearn.feature_selection import mutual_info_classif
from sklearn.metrics import (accuracy_score, precision_score, recall_score, f1_score,
                             roc_auc_score, matthews_corrcoef, cohen_kappa_score,
                             confusion_matrix, average_precision_score, classification_report)

TARGET_NAMES = ["B", "M"]


# ===========================================================================
# 0. Reproducibility
# ===========================================================================
def set_seeds(seed: int = 42):
    """Same seeding as the ICIIBMS notebooks (numpy + tensorflow), plus python's random."""
    os.environ["PYTHONHASHSEED"] = str(seed)
    random.seed(seed)
    np.random.seed(seed)
    tf.random.set_seed(seed)


def library_versions():
    import sklearn
    out = {"tensorflow": tf.__version__, "keras": keras.__version__,
           "numpy": np.__version__, "pandas": pd.__version__,
           "scikit-learn": sklearn.__version__, "opencv": cv2.__version__}
    try:
        import pulp
        out["pulp"] = pulp.__version__
    except Exception:
        out["pulp"] = "not installed"
    out["GPUs"] = [d.name for d in tf.config.list_physical_devices("GPU")]
    return out


# ===========================================================================
# 1. Reading and pre-processing mammograms
# ===========================================================================
def read_mammogram(path: str) -> np.ndarray:
    """Return an 8-bit grayscale image from DICOM, PNG, JPG or PGM."""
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
        img = (img / max(img.max(), 1e-6) * 255.0).astype(np.uint8)
        return img
    img = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise FileNotFoundError(f"Could not read image: {path}")
    # Explicit min-max stretch, same as the DICOM branch above. CBIS-DDSM here comes from a
    # third-party JPEG conversion whose own windowing/stretching is unknown and uncontrolled,
    # while INbreast is read natively via pydicom with an explicit stretch -- without this, the
    # two sources enter CLAHE/resize with unmatched intensity ranges before any genuine
    # population/scanner difference even comes into play. This doesn't undo the JPEG
    # compression artifacts already baked into the file, only harmonizes the controllable part.
    img = img.astype(np.float32)
    img -= img.min()
    img = (img / max(img.max(), 1e-6) * 255.0).astype(np.uint8)
    return img


def crop_breast_region(img: np.ndarray) -> np.ndarray:
    """Crop to the largest bright connected region (the breast) using Otsu's threshold.
    Masks out everything outside that region's contour (not just a bounding-box crop), so no
    background survives inside the returned image -- a plain bounding box around a fan-shaped
    breast still leaves black corners, which a CNN (and Grad-CAM) can learn to key on."""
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


def pad_to_square(img: np.ndarray) -> np.ndarray:
    """Pad to square with the edge pixel replicated outward, not a hard zero border -- a
    constant-zero border creates a sharp synthetic edge a CNN can latch onto, and how much
    padding lands on which side varies by image aspect ratio, which varies systematically
    between datasets (another background-correlated shortcut, on top of the breast mask above)."""
    h, w = img.shape[:2]
    s = max(h, w)
    bottom, right = s - h, s - w
    return cv2.copyMakeBorder(img, 0, bottom, 0, right, borderType=cv2.BORDER_REPLICATE)


def preprocess_mammogram(img: np.ndarray, cfg: dict) -> np.ndarray:
    """Crop -> orient -> CLAHE -> pad -> resize. Returns uint8 (IMG_SIZE, IMG_SIZE)."""
    if cfg.get("CROP_BREAST", True):
        img = crop_breast_region(img)
        img = orient_left(img)
    if cfg.get("APPLY_CLAHE", True):
        clahe = cv2.createCLAHE(clipLimit=cfg.get("CLAHE_CLIP", 2.0),
                                tileGridSize=(cfg.get("CLAHE_TILE", 8),) * 2)
        img = clahe.apply(img)
    img = pad_to_square(img)
    size = cfg["IMG_SIZE"]
    return cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA)


def rotate(img: np.ndarray, angle: float) -> np.ndarray:
    """Identical to the ICIIBMS read_image() rotation (cv2.getRotationMatrix2D + warpAffine)."""
    if angle % 360 == 0:
        return img
    rows, cols = img.shape[:2]
    M = cv2.getRotationMatrix2D((cols / 2, rows / 2), angle, 1)
    return cv2.warpAffine(img, M, (cols, rows))


# ===========================================================================
# 2. Dataset adapters -> one "manifest" table per dataset
#    columns: image_id, patient_id, path, label (0 benign/normal, 1 malignant),
#             dataset, laterality, view, split ('train' | 'test' | ''), note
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


def build_manifest_mias(root: str) -> pd.DataFrame:
    """mini-MIAS (Suckling et al., 1994). Mirrors read_label() from the ICIIBMS notebooks:
    NORM and B -> 0, M -> 1; one row per image (first abnormality kept).
    MIAS images come in left/right pairs (mdb001+mdb002 = one woman), which defines patient_id."""
    info = os.path.join(root, "Info.txt")
    rows = []
    with open(info) as f:
        for line in f:
            w = line.split()
            if len(w) < 3 or not w[0].startswith("mdb"):
                continue
            ref, cls = w[0], w[2]
            sev = w[3] if len(w) > 3 else ""
            rows.append({"image_id": ref, "class": cls, "severity": sev})
    df = pd.DataFrame(rows).drop_duplicates("image_id", keep="first")
    df["label"] = (df["severity"] == "M").astype(int)
    num = df["image_id"].str[3:].astype(int)
    df["patient_id"] = "MIAS_" + ((num + 1) // 2).astype(str).str.zfill(3)
    df["laterality"] = np.where(num % 2 == 1, "L", "R")
    df["view"] = "MLO"
    df["path"] = df["image_id"].apply(lambda r: os.path.join(root, r + ".pgm"))
    df["note"] = df["class"]
    df = df[df["path"].apply(os.path.exists)]
    return _finish(df, "MIAS")


def _cbis_case_tables(csv_dir: str) -> pd.DataFrame:
    files = {
        "mass_case_description_train_set.csv": "train",
        "calc_case_description_train_set.csv": "train",
        "mass_case_description_test_set.csv": "test",
        "calc_case_description_test_set.csv": "test",
    }
    frames = []
    for fn, split in files.items():
        p = os.path.join(csv_dir, fn)
        if not os.path.exists(p):
            raise FileNotFoundError(f"Missing CBIS-DDSM description file: {p}")
        t = pd.read_csv(p)
        t.columns = [c.strip().lower().replace("_", " ") for c in t.columns]
        t["official_split"] = split
        frames.append(t)
    df = pd.concat(frames, ignore_index=True)
    df["case_dir"] = df["image file path"].astype(str).str.split("/").str[0].str.strip()
    df["label"] = (df["pathology"].str.upper() == "MALIGNANT").astype(int)
    return df


def build_manifest_cbis(root: str, layout: str = "tcia") -> pd.DataFrame:
    """CBIS-DDSM (Lee et al., 2017). One row per full-field mammogram.
    * label = 1 if ANY annotated abnormality on that image is MALIGNANT
      (BENIGN and BENIGN_WITHOUT_CALLBACK -> 0).
    * Duplicate mammograms listed under both Mass-* and Calc-* folders are merged.
    * A patient that appears in any official TEST list goes entirely to the test split,
      so no woman contributes images to both splits."""
    csv_dir = os.path.join(root, "csv") if os.path.isdir(os.path.join(root, "csv")) else root
    cases = _cbis_case_tables(csv_dir)

    if layout == "tcia":
        search_roots = [root, os.path.join(root, "CBIS-DDSM")]
        def find_full_mammogram(case_dir):
            for sr in search_roots:
                d = os.path.join(sr, case_dir)
                if os.path.isdir(d):
                    dcms = glob.glob(os.path.join(d, "**", "*.dcm"), recursive=True)
                    full = [p for p in dcms if "full mammogram" in p.lower()]
                    if full:
                        return full[0]
                    if dcms:
                        return sorted(dcms)[0]
            return None
        lookup = {c: find_full_mammogram(c) for c in cases["case_dir"].unique()}
    elif layout == "kaggle-jpeg":
        info = pd.read_csv(os.path.join(csv_dir, "dicom_info.csv"))
        cols = {c.lower(): c for c in info.columns}
        need = ["patientid", "seriesdescription", "image_path"]
        missing = [n for n in need if n not in cols]
        if missing:
            raise KeyError(f"dicom_info.csv lacks {missing}; columns are {list(info.columns)}")
        full = info[info[cols["seriesdescription"]].astype(str).str.contains("full mammogram", case=False)]
        def to_local(p):
            rel = str(p).split("jpeg/", 1)[-1]
            return os.path.join(root, "jpeg", rel)
        lookup = dict(zip(full[cols["patientid"]].astype(str).str.strip(),
                          full[cols["image_path"]].map(to_local)))
    else:
        raise ValueError("layout must be 'tcia' or 'kaggle-jpeg'")

    cases["path"] = cases["case_dir"].map(lookup)
    n_missing = cases["path"].isna().sum()
    if n_missing:
        print(f"[CBIS-DDSM] {n_missing} abnormality rows have no image on disk and are skipped.")
    cases = cases.dropna(subset=["path"])

    cases["laterality"] = cases["left or right breast"].str[0].str.upper()
    cases["view"] = cases["image view"].str.upper()
    cases["key"] = cases["patient id"] + "_" + cases["laterality"] + "_" + cases["view"]
    test_patients = set(cases.loc[cases["official_split"] == "test", "patient id"])

    agg = cases.groupby("key").agg(
        patient_id=("patient id", "first"), path=("path", "first"),
        label=("label", "max"), laterality=("laterality", "first"),
        view=("view", "first"),
        note=("abnormality type", lambda s: "+".join(sorted(set(map(str, s))))),
    ).reset_index().rename(columns={"key": "image_id"})
    agg["split"] = np.where(agg["patient_id"].isin(test_patients), "test", "train")
    return _finish(agg, "CBIS-DDSM")


def build_manifest_inbreast(root: str) -> pd.DataFrame:
    """INbreast (Moreira et al., 2012). External test set.
    BI-RADS 1-3 -> 0, BI-RADS 4a/4b/4c/5/6 -> 1 (a BI-RADS proxy, not biopsy truth).

    Different mirrors of this dataset nest the metadata CSV and AllDICOMs/ at different depths
    (e.g. the official release structure puts AllDICOMs inside an 'INbreast Release 1.0' folder
    one level below the metadata file) -- searched for recursively under `root` instead of
    assuming a fixed, flat layout."""
    csv_matches = glob.glob(os.path.join(root, "**", "INbreast.csv"), recursive=True)
    if not csv_matches:
        csv_matches = glob.glob(os.path.join(root, "**", "*nbreast*.csv"), recursive=True)
    if not csv_matches:
        raise FileNotFoundError(f"No INbreast.csv (or *nbreast*.csv) found anywhere under {root}")
    meta = pd.read_csv(csv_matches[0], sep=";")
    meta.columns = [c.strip().lower() for c in meta.columns]
    dicoms = glob.glob(os.path.join(root, "**", "AllDICOMs", "*.dcm"), recursive=True)
    if not dicoms:
        raise FileNotFoundError(f"No AllDICOMs/*.dcm found anywhere under {root}")
    by_id = {os.path.basename(p).split("_")[0]: p for p in dicoms}
    pid = {os.path.basename(p).split("_")[0]: os.path.basename(p).split("_")[1] for p in dicoms}
    meta["image_id"] = meta["file name"].astype(str).str.strip()
    meta["path"] = meta["image_id"].map(by_id)
    meta = meta.dropna(subset=["path"])
    birads = meta["bi-rads"].astype(str).str.lower().str.strip()
    meta["label"] = birads.str.match(r"^(4|5|6)").astype(int)
    meta["patient_id"] = meta["image_id"].map(pid)
    meta["laterality"] = meta["laterality"].astype(str).str.upper().str[0]
    meta["view"] = meta["view"].astype(str).str.upper()
    meta["note"] = "BI-RADS " + birads
    meta["split"] = "test"
    return _finish(meta, "INBREAST")


def build_manifest_vindr(root: str, birads3: str = "exclude", only_test_split: bool = True) -> pd.DataFrame:
    """VinDr-Mammo (Nguyen et al., 2023; PhysioNet credentialed access). External test set.
    Breast-level BI-RADS 4-5 -> 1; BI-RADS 1-2 -> 0; BI-RADS 3 excluded (or benign)."""
    ann = pd.read_csv(os.path.join(root, "breast-level_annotations.csv"))
    if only_test_split and "split" in ann.columns:
        ann = ann[ann["split"].str.lower() == "test"]
    score = ann["breast_birads"].astype(str).str.extract(r"(\d)")[0].astype(float)
    if birads3 == "exclude":
        ann, score = ann[score != 3], score[score != 3]
    ann = ann.assign(label=(score >= 4).astype(int))
    ann["path"] = ann.apply(lambda r: os.path.join(root, "images", r["study_id"], r["image_id"] + ".dicom"), axis=1)
    ann["patient_id"] = ann["study_id"]
    ann["laterality"] = ann["laterality"].astype(str).str.upper().str[0]
    ann["view"] = ann["view_position"].astype(str).str.upper()
    ann["note"] = ann["breast_birads"].astype(str) + " | " + ann["breast_density"].astype(str)
    ann["split"] = "test"
    return _finish(ann, "VINDR")


def make_synthetic_dataset(root: str, n_patients: int = 60, size: int = 256, seed: int = 42) -> pd.DataFrame:
    """Tiny fake 'mammograms' (bright blob = malignant) used ONLY for the smoke test."""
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
                for k in range(10):
                    a = rng.random() * 2 * np.pi
                    cv2.line(img, c, (int(c[0] + 35 * np.cos(a)), int(c[1] + 35 * np.sin(a))), 210, 2)
            path = os.path.join(root, f"syn_{p:03d}_{side}.png")
            cv2.imwrite(path, img)
            rows.append({"image_id": f"syn_{p:03d}_{side}", "patient_id": f"SYN_{p:03d}",
                         "path": path, "label": label, "laterality": side, "view": "CC",
                         "split": "", "note": "synthetic"})
    return _finish(pd.DataFrame(rows), "SYNTHETIC")


def build_manifest(name: str, data_dirs: dict, cfg: dict, cbis_layout: str = "tcia") -> pd.DataFrame:
    root = data_dirs[name]
    if name == "MIAS":
        return build_manifest_mias(root)
    if name == "CBIS-DDSM":
        return build_manifest_cbis(root, cbis_layout)
    if name == "INBREAST":
        return build_manifest_inbreast(root)
    if name == "VINDR":
        return build_manifest_vindr(root, cfg.get("VINDR_BIRADS3", "exclude"))
    if name == "SYNTHETIC":
        return make_synthetic_dataset(root, seed=cfg["SEED"])
    raise ValueError(name)


def assign_patient_split(df: pd.DataFrame, test_size: float, seed: int) -> pd.DataFrame:
    """Patient-level train/test split for datasets without an official split (MIAS, synthetic)."""
    df = df.copy()
    if (df["split"] != "").all():
        return df
    gss = GroupShuffleSplit(n_splits=1, test_size=test_size, random_state=seed)
    tr, te = next(gss.split(df, df["label"], groups=df["patient_id"]))
    df.loc[df.index[tr], "split"] = "train"
    df.loc[df.index[te], "split"] = "test"
    return df


def assign_calibration_split(df: pd.DataFrame, calib_size: float, seed: int) -> pd.DataFrame:
    """Move a share of the TRAINING patients to split='calib'. These patients are never seen by the
    CNNs or the classifier, so their predictions behave like new patients and give honest triage
    thresholds. (Out-of-fold predictions on training images do not: the CNN feature extractors were
    trained on those images, which made them look far better than on new patients.)"""
    df = df.copy()
    if calib_size <= 0 or (df["split"] == "calib").any():
        return df
    tr = df[df["split"] == "train"]
    gss = GroupShuffleSplit(n_splits=1, test_size=calib_size, random_state=seed)
    _, ca = next(gss.split(tr, tr["label"], groups=tr["patient_id"]))
    df.loc[tr.index[ca], "split"] = "calib"
    return df


def cache_preprocessed(df: pd.DataFrame, cache_dir: str, cfg: dict, overwrite: bool = False) -> pd.DataFrame:
    """Pre-process every image once and save a PNG; adds a 'png' column."""
    out_dir = os.path.join(cache_dir, df["dataset"].iloc[0], str(cfg["IMG_SIZE"]))
    os.makedirs(out_dir, exist_ok=True)
    pngs, t0 = [], time.time()
    for i, r in enumerate(df.itertuples()):
        dst = os.path.join(out_dir, f"{r.image_id}.png")
        if overwrite or not os.path.exists(dst):
            cv2.imwrite(dst, preprocess_mammogram(read_mammogram(r.path), cfg))
        pngs.append(dst)
        if (i + 1) % 250 == 0:
            print(f"  cached {i + 1}/{len(df)} images ({time.time() - t0:.0f}s)")
    df = df.copy()
    df["png"] = pngs
    return df


# ===========================================================================
# 3. Data generator (replaces holding all 45 rotations in RAM)
# ===========================================================================
class MammoSequence(keras.utils.Sequence):
    """Yields (images, labels, sample_weights). Each (image, angle) pair is one sample,
    exactly like the ICIIBMS X/Y arrays, but loaded lazily from the PNG cache.

    random_aug=True switches from the old "expand by a fixed angle list" scheme (every image
    turned into len(angles) literal copies, repeated identically every epoch) to one random
    augmentation drawn fresh per image per access: a small rotation jitter, an optional
    horizontal flip and a brightness jitter. One epoch is then the same size as the underlying
    dataframe (no len(angles)x multiplier on training time), and across EPOCHS passes the model
    still sees a different random view each time -- more augmentation diversity for less compute
    than the fixed set it replaces. Only meant for TRAINING rows; val/test/calib sequences keep
    angles=(0,), random_aug=False (deterministic, unaffected by this)."""

    def __init__(self, df, angles=(0,), batch_size=32, shuffle=False, class_weight=None, seed=42,
                 random_aug=False, rotation_jitter=15.0, hflip=True, brightness_jitter=0.15):
        super().__init__()
        self.paths = df["png"].to_numpy()
        self.labels = df["label"].to_numpy().astype(np.float32)
        self.angles = list(angles)
        self.random_aug = random_aug
        self.rotation_jitter = rotation_jitter
        self.hflip = hflip
        self.brightness_jitter = brightness_jitter
        if random_aug:
            self.index = np.array([(i, None) for i in range(len(self.paths))], dtype=object)
        else:
            self.index = np.array([(i, a) for i in range(len(self.paths)) for a in self.angles], dtype=object)
        self.batch_size = batch_size
        self.shuffle = shuffle
        self.class_weight = class_weight
        self.rng = np.random.default_rng(seed)
        self._order = np.arange(len(self.index))
        if shuffle:
            self.rng.shuffle(self._order)

    def __len__(self):
        return math.ceil(len(self.index) / self.batch_size)

    def sample_labels(self):
        return np.array([self.labels[i] for i, _ in self.index], dtype=np.float32)

    def sample_angles(self):
        # Nominal under random_aug (the real angle is redrawn per access, not fixed per row).
        return np.array([0 if a is None else a for _, a in self.index])

    def sample_rows(self):
        return np.array([i for i, _ in self.index])

    def _augment(self, g):
        a = self.rng.uniform(-self.rotation_jitter, self.rotation_jitter)
        g = rotate(g, a)
        if self.hflip and self.rng.random() < 0.5:
            g = cv2.flip(g, 1)
        if self.brightness_jitter:
            scale = self.rng.uniform(1 - self.brightness_jitter, 1 + self.brightness_jitter)
            g = np.clip(g.astype(np.float32) * scale, 0, 255).astype(g.dtype)
        return g

    def __getitem__(self, b):
        ids = self._order[b * self.batch_size:(b + 1) * self.batch_size]
        x = np.empty((len(ids),) + self._shape(), np.float32)
        y = np.empty(len(ids), np.float32)
        for k, j in enumerate(ids):
            i, a = self.index[j]
            g = cv2.imread(self.paths[i], cv2.IMREAD_GRAYSCALE)
            g = self._augment(g) if self.random_aug else rotate(g, a)
            x[k] = np.repeat(g[..., None], 3, axis=-1)
            y[k] = self.labels[i]
        if self.class_weight is None:
            return x, y
        w = np.where(y == 1, self.class_weight[1], self.class_weight[0]).astype(np.float32)
        return x, y, w

    def _shape(self):
        if not hasattr(self, "_s"):
            g = cv2.imread(self.paths[0], cv2.IMREAD_GRAYSCALE)
            self._s = (g.shape[0], g.shape[1], 3)
        return self._s

    def on_epoch_end(self):
        if self.shuffle:
            self.rng.shuffle(self._order)


def balanced_class_weight(labels) -> dict:
    labels = np.asarray(labels).astype(int)
    n, pos = len(labels), max(labels.sum(), 1)
    neg = max(n - pos, 1)
    return {0: n / (2.0 * neg), 1: n / (2.0 * pos)}


# ===========================================================================
# 4. Stage 1 -- transfer-learning models (same head as ICIIBMS)
# ===========================================================================
APPS = {
    "InceptionV3":    (keras.applications.InceptionV3,    "tf"),
    "ResNet50":       (keras.applications.ResNet50,       "caffe"),
    "MobileNet":      (keras.applications.MobileNet,      "tf"),
    "VGG16":          (keras.applications.VGG16,          "caffe"),
    "VGG19":          (keras.applications.VGG19,          "caffe"),
    "Xception":       (keras.applications.Xception,       "tf"),
    "DenseNet169":    (keras.applications.DenseNet169,    "torch"),
    "EfficientNetB7": (keras.applications.EfficientNetB7, "none"),
}
MODEL_FILE_PREFIX = {m: f"{i + 1:02d}-{m}" for i, m in enumerate(APPS)}  # 01-InceptionV3 ... (ICIIBMS naming)


def _preprocessing_layers(mode: str):
    """Keras-native versions of each application's preprocess_input (serialisable, no Lambda).
    Grayscale mammograms are copied into 3 identical channels, so caffe's RGB->BGR swap is a no-op."""
    if mode == "tf":
        return [layers.Rescaling(1.0 / 127.5, offset=-1.0, name="prep_tf")]
    if mode == "torch":
        return [layers.Rescaling(1.0 / 255.0, name="prep_scale"),
                layers.Normalization(mean=[0.485, 0.456, 0.406],
                                     variance=[0.229 ** 2, 0.224 ** 2, 0.225 ** 2], name="prep_torch")]
    if mode == "caffe":
        return [layers.Normalization(mean=[103.939, 116.779, 123.68], variance=[1.0, 1.0, 1.0], name="prep_caffe")]
    return []  # EfficientNet rescales internally


def build_transfer_model(arch: str, img_size: int = 224, weights="imagenet", lr: float = 1e-3,
                          fine_tune_layers: int = 0) -> keras.Model:
    """ImageNet backbone -> Flatten -> Dense(512, ReLU) -> Dense(1, sigmoid).
    Identical head to ICIIBMS train_model(); the Dense(512) output is the feature vector.

    fine_tune_layers=0 (default) keeps the whole backbone frozen, exactly as before. A positive
    value unfreezes only the LAST N layers of the backbone (typically its final conv block),
    so the features can adapt a little to mammogram texture instead of staying pure ImageNet --
    the rest of the backbone (most of it) stays frozen, so this adds only a modest amount of
    extra backprop per step, not a full fine-tune. Set back to 0 if a particular architecture
    becomes unstable with this on."""
    app, mode = APPS[arch]
    inp = keras.Input(shape=(img_size, img_size, 3), name="mammogram")
    x = inp
    for lyr in _preprocessing_layers(mode):
        x = lyr(x)
    base = app(include_top=False, weights=weights, input_shape=(img_size, img_size, 3))
    if fine_tune_layers and fine_tune_layers > 0:
        base.trainable = True
        for lyr in base.layers[:-fine_tune_layers]:
            lyr.trainable = False
        training_flag = None  # let BatchNorm layers in the unfrozen tail update their running stats
    else:
        base.trainable = False
        training_flag = False
    x = base(x, training=training_flag)
    x = layers.Flatten(name="flatten")(x)
    feats = layers.Dense(512, activation="relu", name="feature_dense")(x)
    # dtype="float32" here is a no-op under the default float32 policy, but is required for
    # numerical stability if a notebook sets mixed_float16 globally (see the GPU-setup cell) --
    # the output layer and loss must stay float32 even when the rest of the network computes
    # in float16 to save GPU memory.
    out = layers.Dense(1, activation="sigmoid", name="prediction", dtype="float32")(feats)
    model = keras.Model(inp, out, name=f"TL_{arch}")
    model.compile(optimizer=keras.optimizers.Adam(learning_rate=lr), loss="binary_crossentropy",
                  metrics=["accuracy", keras.metrics.AUC(name="auc")])
    return model


def compute_metrics(y_true, prob, threshold: float = 0.5) -> dict:
    """Same metrics as ICIIBMS (weighted P/R/F1, ROC-AUC, MCC, kappa) + sensitivity/specificity/PR-AUC."""
    y_true = np.asarray(y_true).astype(int).ravel()
    prob = np.asarray(prob).astype(float).ravel()
    pred = (prob > threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, pred, labels=[0, 1]).ravel()
    two_classes = len(np.unique(y_true)) == 2
    return OrderedDict(
        Accuracy=accuracy_score(y_true, pred),
        Precision=precision_score(y_true, pred, average="weighted", zero_division=0),
        Recall=recall_score(y_true, pred, average="weighted", zero_division=0),
        F1=f1_score(y_true, pred, average="weighted", zero_division=0),
        ROC_AUC=roc_auc_score(y_true, prob) if two_classes else np.nan,
        MCC=matthews_corrcoef(y_true, pred),
        Kappa=cohen_kappa_score(y_true, pred),
        Sensitivity=tp / max(tp + fn, 1),
        Specificity=tn / max(tn + fp, 1),
        PR_AUC=average_precision_score(y_true, prob) if two_classes else np.nan,
    )


def print_metrics(m: dict, title: str = ""):
    if title:
        print(f"\n{title}")
    for k, v in m.items():
        print(f"{k}: {np.round(v, 4) if isinstance(v, (int, float, np.number)) else v}")


def plot_confusion(y_true, prob, title="Confusion Matrix", threshold=0.5, ax=None):
    cm = confusion_matrix(np.asarray(y_true).astype(int), (np.asarray(prob) > threshold).astype(int), labels=[0, 1])
    if ax is None:
        plt.figure(figsize=(6, 5))
        ax = plt.gca()
    sns.heatmap(cm, annot=True, fmt="d", cmap="Blues", cbar=False,
                xticklabels=TARGET_NAMES, yticklabels=TARGET_NAMES, annot_kws={"size": 14}, ax=ax)
    ax.set_xlabel("Predicted labels")
    ax.set_ylabel("True labels")
    ax.set_title(title)
    return ax


def Train_Val_Plot(all_history, title="MODEL'S METRICS VISUALIZATION"):
    """Same figure as the ICIIBMS notebooks: accuracy and loss per fold."""
    n = len(all_history)
    fig, axs = plt.subplots(nrows=n, ncols=2, figsize=(14, 4 * n), squeeze=False)
    fig.suptitle(title)
    for i, h in enumerate(all_history):
        h = h.history if hasattr(h, "history") else h
        axs[i, 0].plot(h["accuracy"], label="Training Accuracy")
        axs[i, 0].plot(h["val_accuracy"], "--", label="Validation Accuracy")
        axs[i, 0].set_title(f"History of Accuracy (Fold {i + 1})")
        axs[i, 0].set_xlabel("Epochs"); axs[i, 0].legend()
        axs[i, 1].plot(h["loss"], label="Training Loss")
        axs[i, 1].plot(h["val_loss"], "--", label="Validation Loss")
        axs[i, 1].set_title(f"History of Loss (Fold {i + 1})")
        axs[i, 1].set_xlabel("Epochs"); axs[i, 1].legend()
    plt.tight_layout()
    return fig


def save_model_file(model, path_no_ext: str, fmt: str = "h5") -> str:
    path = f"{path_no_ext}.{fmt}"
    model.save(path)
    return path


def _stage1_callbacks(cfg):
    """Early stopping on validation AUC (best epoch's weights kept) and a learning-rate cut on plateaus.
    Not in the ICIIBMS notebooks: added because fixed 20-epoch training at lr=1e-3 collapsed some folds."""
    cbs = []
    if cfg.get("EARLY_STOP_PATIENCE"):
        cbs.append(keras.callbacks.EarlyStopping(monitor="val_auc", mode="max", patience=cfg["EARLY_STOP_PATIENCE"],
                                                 restore_best_weights=True))
        cbs.append(keras.callbacks.ReduceLROnPlateau(monitor="val_loss", factor=0.5, patience=2, min_lr=1e-6))
    return cbs


def summarize_stage1_from_disk(result_dir: str, archs) -> pd.DataFrame:
    """Stage 1 summary from the per-CNN fold files, so it lists every CNN even when notebook 00
    was run across several sessions (the in-memory results only hold the CNNs of the last session)."""
    rows = []
    for a in archs:
        p = os.path.join(result_dir, f"stage1_{a}_folds.csv")
        if os.path.exists(p):
            rows.append(summarize_folds(pd.read_csv(p), a))
    return pd.DataFrame(rows)


def _progress_dir(model_dir, arch):
    d = os.path.join(model_dir, "_progress", arch)
    os.makedirs(d, exist_ok=True)
    return d


def _save_fold_progress(model_dir, arch, fold, row, prob, history, best):
    """Write one finished fold to disk so a stopped session can resume at the next fold."""
    d = _progress_dir(model_dir, arch)
    np.save(os.path.join(d, f"fold{fold + 1}_test_prob.npy"), prob)
    with open(os.path.join(d, f"fold{fold + 1}.json"), "w") as f:
        json.dump({"row": {k: (float(v) if isinstance(v, (np.floating, np.integer)) else v) for k, v in row.items()},
                   "history": {k: [float(x) for x in v] for k, v in history.items()},
                   "best_val_auc": float(best[0]), "best_model_path": best[1]}, f)


def _load_fold_progress(model_dir, arch, n_folds):
    """Return the folds already finished for this CNN (in order, stopping at the first gap)."""
    d = _progress_dir(model_dir, arch)
    done = []
    for k in range(1, n_folds + 1):
        js, npy = os.path.join(d, f"fold{k}.json"), os.path.join(d, f"fold{k}_test_prob.npy")
        if not (os.path.exists(js) and os.path.exists(npy)):
            break
        with open(js) as f:
            rec = json.load(f)
        rec["prob"] = np.load(npy)
        done.append(rec)
    return done


def kfold_transfer_learning(arch, train_df, test_df, cfg, model_dir, verbose=1, resume=True):
    """5-fold CV of one CNN, mirroring the ICIIBMS 'KFolds' section, but with folds grouped
    by patient and a fresh model per fold. Each fold model predicts the held-out test set;
    the fold with the best validation AUC is saved for Stage 2 feature extraction.

    resume=True: every finished fold is saved under models/_progress/<arch>/. Re-running the
    cell after a session stopped skips the finished folds (and returns at once if all are done),
    so the 8 CNNs can be trained across several 6-hour Paperspace sessions."""
    gkf = GroupKFold(n_splits=cfg["N_FOLDS"])
    test_seq = MammoSequence(test_df, cfg["TEST_ANGLES"], cfg["BATCH_SIZE"])
    y_test = test_seq.sample_labels()
    histories, fold_rows, fold_probs, best = [], [], [], (-1.0, None)
    done = _load_fold_progress(model_dir, arch, cfg["N_FOLDS"]) if resume else []
    for rec in done:
        histories.append(rec["history"]); fold_rows.append(rec["row"]); fold_probs.append(rec["prob"])
        best = (rec["best_val_auc"], rec["best_model_path"])
    if done:
        print(f"[{arch}] resuming: folds 1-{len(done)} already finished (best val AUC so far {best[0]:.4f})")
    for fold, (tr, va) in enumerate(gkf.split(train_df, train_df["label"], groups=train_df["patient_id"])):
        if fold < len(done):
            continue
        set_seeds(cfg["SEED"] + fold)
        t0 = time.time()
        print(f"[{arch}] Fold {fold + 1}/{cfg['N_FOLDS']}")
        tr_df, va_df = train_df.iloc[tr], train_df.iloc[va]
        cw = balanced_class_weight(tr_df["label"]) if cfg["USE_CLASS_WEIGHT"] else None
        lr = cfg["LEARNING_RATE"]
        batch_size = cfg["BATCH_SIZE"]
        collapse_attempts_left = cfg.get("COLLAPSE_RETRIES", 1)
        oom_retries_left = cfg.get("OOM_RETRIES", 3)
        while True:
            # Random on-the-fly augmentation (rotation jitter + flip + brightness) instead of the old
            # fixed TRAIN_ANGLES copy expansion -- one epoch is now len(tr_df) samples, not
            # len(tr_df) * len(TRAIN_ANGLES), which was the main thing making Stage 1 slow.
            tr_seq = MammoSequence(tr_df, cfg["TEST_ANGLES"], batch_size, shuffle=True, class_weight=cw,
                                    seed=cfg["SEED"] + fold, random_aug=True,
                                    rotation_jitter=cfg.get("TRAIN_ROTATION_JITTER", 15.0),
                                    hflip=cfg.get("TRAIN_HFLIP", True),
                                    brightness_jitter=cfg.get("TRAIN_BRIGHTNESS_JITTER", 0.15))
            va_seq = MammoSequence(va_df, cfg["TEST_ANGLES"], batch_size)
            keras.backend.clear_session()
            gc.collect()
            model = build_transfer_model(arch, cfg["IMG_SIZE"], cfg["WEIGHTS"], lr,
                                          fine_tune_layers=cfg.get("FINE_TUNE_LAYERS", 0))
            try:
                h = model.fit(tr_seq, validation_data=va_seq, epochs=cfg["EPOCHS"], verbose=verbose,
                              callbacks=_stage1_callbacks(cfg))
            except tf.errors.ResourceExhaustedError:
                # GPU ran out of memory mid-fold (seen with fine-tuning on heavier backbones like
                # VGG16/19, where unfreezing conv layers adds a lot of backprop memory). Rather than
                # losing the whole run, shrink the batch size and retry this fold from scratch --
                # finished folds are already saved to disk, so nothing earlier is lost.
                del model
                keras.backend.clear_session()
                gc.collect()
                if oom_retries_left <= 0 or batch_size <= 4:
                    raise
                oom_retries_left -= 1
                old_bs, batch_size = batch_size, max(4, batch_size // 2)
                print(f"  [{arch}] fold {fold + 1}: out of GPU memory at batch size {old_bs}, "
                      f"retrying at batch size {batch_size}")
                continue
            va_prob = model.predict(va_seq, verbose=0).ravel()
            if np.std(va_prob) > 1e-4:
                break
            # Constant output = the Dense-512 ReLU units died (seen with lr=1e-3 on CBIS-DDSM). Retry slower.
            if collapse_attempts_left > 0:
                collapse_attempts_left -= 1
                lr /= 10
                print(f"  [{arch}] fold {fold + 1}: constant predictions, retrying with learning rate {lr:g}")
            else:
                print(f"  [{arch}] fold {fold + 1}: still constant after retry (validation AUC 0.5); kept as is")
                break
        histories.append(h.history)
        va_auc = roc_auc_score(va_seq.sample_labels(), va_prob) if len(np.unique(va_seq.sample_labels())) == 2 else 0.0
        prob = model.predict(test_seq, verbose=0).ravel()
        m = compute_metrics(y_test, prob)
        m["Fold"], m["Val_AUC"], m["Time_s"] = fold + 1, va_auc, time.time() - t0
        fold_rows.append(m)
        fold_probs.append(prob)
        print(f"  val AUC={va_auc:.4f} | test acc={m['Accuracy']:.4f} AUC={m['ROC_AUC']:.4f} MCC={m['MCC']:.4f} | {m['Time_s']:.0f}s")
        if va_auc > best[0]:
            best = (va_auc, save_model_file(model, os.path.join(model_dir, MODEL_FILE_PREFIX[arch]), cfg["SAVE_FORMAT"]))
        if resume:
            _save_fold_progress(model_dir, arch, fold, m, prob, h.history, best)
    folds = pd.DataFrame(fold_rows)
    return {"arch": arch, "folds": folds, "histories": histories, "test_probs": np.array(fold_probs),
            "y_test": y_test, "best_model_path": best[1]}


def summarize_folds(folds: pd.DataFrame, name: str) -> dict:
    cols = ["Time_s", "Accuracy", "Precision", "Recall", "F1", "ROC_AUC", "MCC", "Kappa",
            "Sensitivity", "Specificity", "PR_AUC"]
    row = {"Model": name}
    for c in cols:
        if c in folds:
            row[c] = folds[c].mean()
            row[c + "_SD"] = folds[c].std(ddof=1) if len(folds) > 1 else 0.0
    return row


# ===========================================================================
# 5. Stage 2 -- feature extraction
# ===========================================================================
def load_model_file(path):
    return keras.models.load_model(path, compile=False)


def feature_extractor(model) -> keras.Model:
    """Output of the layer before the classifier (Dense 512), as in ICIIBMS extract_features()."""
    return keras.Model(model.inputs, model.get_layer("feature_dense").output)


def extract_features(model, seq) -> np.ndarray:
    return feature_extractor(model).predict(seq, verbose=0)


def zero_variance_mask(train_features: np.ndarray) -> np.ndarray:
    """ICIIBMS remove_zero(): keep columns whose std != 0 -- computed on TRAINING data only."""
    return np.std(train_features, axis=0) != 0


# ===========================================================================
# 6. BWM-MCDM feature selection (Abellana & Lao, 2023; Rezaei, 2015/2016)
# ===========================================================================
BWM_SCALE = [(0.2, 1, "Very Weak"), (0.4, 3, "Weak"), (0.6, 5, "Fair"),
             (0.8, 7, "Strong"), (np.inf, 9, "Very Strong")]  # Table I of ICIIBMS


def step_1_correlations(features: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Step 1: point-biserial correlation of every feature with the binary label
    (Pearson r with a 0/1 variable is the point-biserial coefficient)."""
    y = np.asarray(y, float)
    f = features - features.mean(axis=0)
    yc = y - y.mean()
    denom = np.sqrt((f ** 2).sum(axis=0) * (yc ** 2).sum())
    return np.divide(f.T @ yc, denom, out=np.zeros(features.shape[1]), where=denom > 0)


def step_2_best_worst(R: np.ndarray):
    """Step 2: best = largest |r|, worst = smallest |r|."""
    a = np.abs(R)
    return int(np.argmax(a)), int(np.argmin(a))


def phi(distance: float) -> int:
    """Step 4 mapping (Table I): distance between two correlations -> BWM rating 1/3/5/7/9."""
    d = abs(float(distance))
    for upper, rating, _ in BWM_SCALE:
        if d < upper:
            return rating
    return 9


def step_3_4_comparison_vectors(R: np.ndarray, cB: int, cW: int, use_abs: bool = True):
    """Steps 3-4: Best-to-Others (aB) and Others-to-Worst (aW) vectors.
    use_abs=True ranks features by |r| (direction of association is not relevance);
    use_abs=False reproduces the ICIIBMS notebook (signed r)."""
    r = np.abs(R) if use_abs else np.asarray(R)
    aB = np.array([phi(r[cB] - r[j]) for j in range(len(r))], float)
    aW = np.array([phi(r[j] - r[cW]) for j in range(len(r))], float)
    return aB, aW


def _bwm_rows(aB, aW, cB, cW, formulation):
    """Inequality rows (coefficients on w_0..w_{n-1}) of the BWM model; each row is '<= xi'."""
    n = len(aB)
    rows = []
    for j in range(n):
        r = np.zeros(n); r[cB] += 1; r[j] -= aB[j]; rows.append(r)               # w_B - a_Bj w_j
        if formulation == "linear":
            rows.append(-rows[-1].copy())                                         # a_Bj w_j - w_B
        else:
            r = np.zeros(n); r[j] += 1; r[cB] -= 1 / aB[j]; rows.append(r)        # w_j - w_B / a_Bj
        r = np.zeros(n); r[j] += 1; r[cW] -= aW[j]; rows.append(r)               # w_j - a_jW w_W
        if formulation == "linear":
            rows.append(-rows[-1].copy())                                         # a_jW w_W - w_j
        else:
            r = np.zeros(n); r[cW] += 1; r[j] -= 1 / aW[j]; rows.append(r)        # w_W - w_j / a_jW
    return np.array(rows)


def step_5_bwm_weights(aB, aW, cB, cW, formulation: str = "linear", solver: str = "scipy"):
    """Step 5: optimal weights w* and consistency indicator xi* by linear programming.
    'linear'  : Rezaei (2016) linear BWM  |w_B - a_Bj w_j| <= xi,  |w_j - a_jW w_W| <= xi
    'iciibms' : the exact constraint set used in the ICIIBMS notebook.
    solver='scipy' uses HiGHS via scipy.optimize.linprog (no extra install);
    solver='pulp' uses PuLP/CBC as in ICIIBMS (needs pulp<3, see requirements.txt)."""
    n = len(aB)
    if n == 1:
        return np.array([1.0]), 0.0
    if solver == "scipy":
        from scipy.optimize import linprog
        rows = _bwm_rows(aB, aW, cB, cW, formulation)
        A_ub = np.hstack([rows, -np.ones((len(rows), 1))])            # row . w - xi <= 0
        A_eq = np.hstack([np.ones((1, n)), np.zeros((1, 1))])          # sum w = 1
        c = np.zeros(n + 1); c[-1] = 1.0                               # minimise xi
        res = linprog(c, A_ub=A_ub, b_ub=np.zeros(len(rows)), A_eq=A_eq, b_eq=[1.0],
                      bounds=[(0, None)] * (n + 1), method="highs")
        if not res.success:
            raise RuntimeError(f"BWM LP failed: {res.message}")
        return res.x[:n], float(res.x[-1])
    import pulp
    prob = pulp.LpProblem("BWM", pulp.LpMinimize)
    w = [pulp.LpVariable(f"w{j}", lowBound=0) for j in range(n)]
    xi = pulp.LpVariable("xi", lowBound=0)
    prob += xi
    for j in range(n):
        if formulation == "linear":
            prob += w[cB] - aB[j] * w[j] <= xi
            prob += aB[j] * w[j] - w[cB] <= xi
            prob += w[j] - aW[j] * w[cW] <= xi
            prob += aW[j] * w[cW] - w[j] <= xi
        else:
            prob += w[cB] - aB[j] * w[j] <= xi
            prob += w[j] - (1 / aB[j]) * w[cB] <= xi
            prob += w[j] - aW[j] * w[cW] <= xi
            prob += w[cW] - (1 / aW[j]) * w[j] <= xi
    prob += pulp.lpSum(w) == 1
    prob.solve(pulp.PULP_CBC_CMD(msg=False))
    return np.array([v.varValue or 0.0 for v in w]), float(xi.varValue or 0.0)


def step_6_select(w_star: np.ndarray, threshold="mean"):
    """Step 6: rank by weight and keep features with weight >= threshold (ICIIBMS: the mean)."""
    t = float(np.mean(w_star)) if threshold == "mean" else float(threshold)
    keep = np.where(w_star >= t - 1e-12)[0]
    order = np.argsort(w_star)[::-1]
    return keep, order, t


def bwm_feature_selection(train_features, y_train, formulation="linear", threshold="mean", use_abs=None):
    """Run Steps 1-6 for one CNN's feature matrix (training data only)."""
    if use_abs is None:
        use_abs = formulation == "linear"
    R = step_1_correlations(train_features, y_train)
    cB, cW = step_2_best_worst(R)
    aB, aW = step_3_4_comparison_vectors(R, cB, cW, use_abs)
    w, xi = step_5_bwm_weights(aB, aW, cB, cW, formulation)
    keep, order, t = step_6_select(w, threshold)
    return {"R": R, "cB": cB, "cW": cW, "aB": aB, "aW": aW, "weights": w, "xi": xi,
            "threshold": t, "selected": keep, "ranking": order}


def mi_feature_selection(train_features, y_train, threshold=0.01, seed=42):
    """Mutual-information filter (Jafari & Karami, 2023), threshold 0.01 as in ICIIBMS."""
    scores = mutual_info_classif(train_features, y_train, random_state=seed)
    return {"scores": scores, "selected": np.where(scores > threshold)[0], "threshold": threshold}


def plot_correlation_frequency(R, title):
    """ICIIBMS plot_frequency(): count of correlations per range."""
    bins = [-1, -0.6, -0.2, 0.2, 0.6, 1]
    labels = ["(-1,-0.6)", "(-0.6,-0.2)", "(-0.2,0.2)", "(0.2,0.6)", "(0.6,1)"]
    freq, _ = np.histogram(R, bins=bins)
    plt.figure(figsize=(6, 3.5))
    plt.bar(labels, freq, color="#3a6ea5")
    plt.title(title); plt.xlabel("Correlation range"); plt.ylabel("Frequency")
    plt.xticks(rotation=-30); plt.tight_layout()
    return pd.DataFrame({"Frequency": freq}, index=labels)


# ===========================================================================
# 7. Stage 3 -- neural-network classifier on concatenated features (ICIIBMS head)
# ===========================================================================
def build_nn(input_dim: int) -> keras.Model:
    """Dense128-ReLU -> Dropout .5 -> Dense64-ReLU -> Dropout .3 -> Dense1-sigmoid (ICIIBMS)."""
    m = keras.Sequential([
        keras.Input(shape=(input_dim,)),
        layers.Dense(128, activation="relu"),
        layers.Dropout(0.5),
        layers.Dense(64, activation="relu"),
        layers.Dropout(0.3),
        layers.Dense(1, activation="sigmoid"),
    ])
    m.compile(optimizer="adam", loss="binary_crossentropy", metrics=["accuracy"])
    return m


def cv_neural_network(name, X_train, y_train, groups, X_test, y_test, cfg,
                      block_slices=None, train_angles=None, verbose=0):
    """5-fold CV (grouped by patient). Each fold: fresh NN + StandardScaler fitted on the fold.
    Returns per-fold test metrics (the ICIIBMS reporting style), out-of-fold probabilities
    for triage-threshold selection, and per-CNN 'block' permutation importance."""
    set_seeds(cfg["SEED"])
    gkf = GroupKFold(n_splits=cfg["N_FOLDS"])
    oof = np.full(len(y_train), np.nan)
    rows, hists, test_probs, block_drop = [], [], [], []
    rng = np.random.default_rng(cfg["SEED"])
    for fold, (tr, va) in enumerate(gkf.split(X_train, y_train, groups)):
        t0 = time.time()
        sc = StandardScaler().fit(X_train[tr])
        Xtr, Xva, Xte = sc.transform(X_train[tr]), sc.transform(X_train[va]), sc.transform(X_test)
        cw = balanced_class_weight(y_train[tr]) if cfg["USE_CLASS_WEIGHT"] else None
        keras.backend.clear_session()
        nn = build_nn(Xtr.shape[1])
        h = nn.fit(Xtr, y_train[tr], validation_data=(Xva, y_train[va]), epochs=cfg["NN_EPOCHS"],
                   batch_size=cfg["NN_BATCH_SIZE"], class_weight=cw, shuffle=True, verbose=verbose)
        hists.append(h.history)
        oof[va] = nn.predict(Xva, verbose=0).ravel()
        p = nn.predict(Xte, verbose=0).ravel()
        test_probs.append(p)
        m = compute_metrics(y_test, p)
        m["Fold"], m["Time_s"] = fold + 1, time.time() - t0
        rows.append(m)
        if block_slices:
            base = roc_auc_score(y_train[va], oof[va]) if len(np.unique(y_train[va])) == 2 else np.nan
            drops = {}
            for blk, sl in block_slices.items():
                Xp = Xva.copy()
                Xp[:, sl] = Xp[rng.permutation(len(Xp))][:, sl]
                pp = nn.predict(Xp, verbose=0).ravel()
                drops[blk] = base - roc_auc_score(y_train[va], pp) if not np.isnan(base) else np.nan
            block_drop.append(drops)
        print(f"[{name}] fold {fold + 1}: acc={m['Accuracy']:.4f} AUC={m['ROC_AUC']:.4f} MCC={m['MCC']:.4f} ({m['Time_s']:.1f}s)")
    out = {"name": name, "folds": pd.DataFrame(rows), "histories": hists, "oof": oof,
           "test_probs": np.array(test_probs), "n_features": X_train.shape[1]}
    if block_slices:
        out["block_importance"] = pd.DataFrame(block_drop).mean().to_dict()
    return out


def fit_final_nn(X_train, y_train, cfg):
    """Final classifier for the CDSS, trained on all training data after CV."""
    set_seeds(cfg["SEED"])
    sc = StandardScaler().fit(X_train)
    cw = balanced_class_weight(y_train) if cfg["USE_CLASS_WEIGHT"] else None
    keras.backend.clear_session()
    nn = build_nn(X_train.shape[1])
    nn.fit(sc.transform(X_train), y_train, epochs=cfg["NN_EPOCHS"], batch_size=cfg["NN_BATCH_SIZE"],
           class_weight=cw, shuffle=True, verbose=0)
    return nn, sc


def friedman_nemenyi(summary: pd.DataFrame, methods, metrics=("Accuracy", "Precision", "Recall", "F1", "ROC_AUC", "MCC")):
    """ICIIBMS Table VI/VII: Friedman test with metrics as blocks and methods as treatments,
    followed by the Nemenyi post-hoc test (Demsar, 2006)."""
    from scipy.stats import friedmanchisquare
    data = np.array([[summary.loc[m, k] for m in methods] for k in metrics])
    stat, p = friedmanchisquare(*data.T)
    n, k = data.shape
    kendall_w = stat / (n * (k - 1))
    try:
        import scikit_posthocs as sp
        nemenyi = sp.posthoc_nemenyi_friedman(pd.DataFrame(data, columns=list(methods)))
    except Exception as e:  # scikit-posthocs not installed
        nemenyi = pd.DataFrame({"error": [str(e)]})
    return {"chi2": stat, "p_value": p, "kendall_W": kendall_w, "nemenyi": nemenyi, "data": data}


def results_to_latex(df: pd.DataFrame, path: str, caption: str, label: str,
                     cols=("Accuracy", "F1", "ROC_AUC", "MCC", "Sensitivity", "Specificity")):
    """Writes a LaTeX table (mean +- SD) that can be \\input{} into the Overleaf paper."""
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
# 8. Stage 4 -- explainability, triage tiers, inference bundle
# ===========================================================================
def _backbone(model):
    return [l for l in model.layers if isinstance(l, keras.Model)][0]


def last_conv_layer_name(base) -> str:
    for lyr in reversed(base.layers):
        try:
            shp = lyr.output.shape
        except Exception:
            continue
        if len(shp) == 4 and not isinstance(lyr, keras.layers.InputLayer):
            return lyr.name
    raise ValueError("No 4-D layer found in backbone")


def grad_cam(model, image_3ch: np.ndarray) -> np.ndarray:
    """Grad-CAM (Selvaraju et al., 2017) on the last convolutional block of the frozen backbone.
    image_3ch: float32 (H, W, 3) in 0-255. Returns a heat-map in [0, 1] of size (H, W)."""
    base = _backbone(model)
    conv_name = last_conv_layer_name(base)
    grad_model = keras.Model(base.inputs, [base.get_layer(conv_name).output, base.output])
    x = tf.convert_to_tensor(image_3ch[None], tf.float32)
    with tf.GradientTape() as tape:
        conv_out = None
        for lyr in model.layers:
            if isinstance(lyr, keras.layers.InputLayer):
                continue
            if lyr is base:
                conv_out, x = grad_model(x, training=False)
            else:
                x = lyr(x, training=False)
        score = x[:, 0]
    grads = tape.gradient(score, conv_out)
    w = tf.reduce_mean(grads, axis=(1, 2), keepdims=True)
    cam = tf.nn.relu(tf.reduce_sum(w * conv_out, axis=-1))[0].numpy()
    cam = cv2.resize(cam, (image_3ch.shape[1], image_3ch.shape[0]))
    return cam / cam.max() if cam.max() > 0 else cam


def fuse_cams(cams: dict, contributions: dict) -> np.ndarray:
    """Weighted average of per-CNN Grad-CAMs; weight = that CNN's contribution to the final
    classifier (AUC drop when its feature block is permuted, floored at 0)."""
    wts = {k: max(float(contributions.get(k, 0.0)), 0.0) for k in cams}
    if sum(wts.values()) == 0:
        wts = {k: 1.0 for k in cams}
    fused = sum(wts[k] * cams[k] for k in cams) / sum(wts.values())
    return fused / fused.max() if fused.max() > 0 else fused


def overlay(gray: np.ndarray, cam: np.ndarray, alpha: float = 0.4) -> np.ndarray:
    heat = cv2.applyColorMap((cam * 255).astype(np.uint8), cv2.COLORMAP_JET)
    base = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    return cv2.addWeighted(base, 1 - alpha, heat, alpha, 0)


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


class CDSSPredictor:
    """Loads the bundle written by notebook 03 and scores one mammogram end to end.
    This is the class the CDSS back end (FastAPI service) wraps."""

    def __init__(self, bundle_dir: str):
        import joblib
        self.dir = bundle_dir
        with open(os.path.join(bundle_dir, "bundle.json")) as f:
            self.meta = json.load(f)
        self.models = {a: load_model_file(os.path.join(bundle_dir, p)) for a, p in self.meta["cnn_models"].items()}
        self.extractors = {a: feature_extractor(m) for a, m in self.models.items()}
        sj = os.path.join(bundle_dir, "scaler.json")
        if os.path.exists(sj):  # written by notebook 04: no scikit-learn pickle needed at serving time
            with open(sj) as f:
                s = json.load(f)
            self._mean, self._scale = np.asarray(s["mean"], np.float64), np.asarray(s["scale"], np.float64)
            self.scaler = None
        else:
            self.scaler = joblib.load(os.path.join(bundle_dir, "scaler.joblib"))
        self.nn = load_model_file(os.path.join(bundle_dir, self.meta["classifier"]))

    def preprocess(self, path):
        return preprocess_mammogram(read_mammogram(path), self.meta["preprocessing"])

    def predict(self, path: str, with_heatmap: bool = True) -> dict:
        t0 = time.time()
        g = self.preprocess(path)
        x = np.repeat(g[..., None], 3, axis=-1).astype(np.float32)
        blocks = []
        for a in self.meta["cnn_order"]:
            f = self.extractors[a].predict(x[None], verbose=0)[0]
            f = f[np.array(self.meta["zero_var_keep"][a], dtype=int)]
            blocks.append(f[np.array(self.meta["selected"][a], dtype=int)])
        v = np.concatenate(blocks)[None]
        z = self.scaler.transform(v) if self.scaler is not None else ((v - self._mean) / self._scale).astype(np.float32)
        p = float(self.nn.predict(z, verbose=0).ravel()[0])
        tier = str(assign_tier([p], self.meta["thresholds"])[0])
        out = {"probability_malignant": round(p, 4), "risk_tier": tier,
               "thresholds": self.meta["thresholds"],
               "model_contributions": self.meta["block_importance"],
               "n_features_used": int(sum(len(v) for v in self.meta["selected"].values())),
               "model_version": self.meta["version"], "latency_s": None}
        if with_heatmap:
            cams = {a: grad_cam(self.models[a], x) for a in self.meta["cnn_order"]}
            fused = fuse_cams(cams, self.meta["block_importance"])
            out["heatmap"] = fused
            out["overlay_bgr"] = overlay(g, fused)
        out["latency_s"] = round(time.time() - t0, 3)
        return out


# ===========================================================================
# 9. Packaging the final model for the MII app (notebook 04)
# ===========================================================================
def _sha256(path: str) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_scaler_json(bundle_dir: str) -> dict:
    """Store the StandardScaler as plain numbers (mean, scale), so the app does not depend on the
    scikit-learn version used for training."""
    import joblib
    sc = joblib.load(os.path.join(bundle_dir, "scaler.joblib"))
    s = {"mean": [float(x) for x in sc.mean_], "scale": [float(x) for x in sc.scale_]}
    with open(os.path.join(bundle_dir, "scaler.json"), "w") as f:
        json.dump(s, f)
    return s


def write_checksums(bundle_dir: str) -> dict:
    """SHA-256 of every file in the bundle (the app refuses a bundle whose files do not match)."""
    sums = {}
    for root, _, files in os.walk(bundle_dir):
        for fn in sorted(files):
            p = os.path.join(root, fn)
            rel = os.path.relpath(p, bundle_dir)
            if rel != "checksums.json":
                sums[rel] = _sha256(p)
    with open(os.path.join(bundle_dir, "checksums.json"), "w") as f:
        json.dump(sums, f, indent=1, sort_keys=True)
    return sums


def verify_checksums(bundle_dir: str) -> list:
    """Return the files whose SHA-256 differs from checksums.json (empty list = bundle intact)."""
    with open(os.path.join(bundle_dir, "checksums.json")) as f:
        sums = json.load(f)
    return [rel for rel, h in sums.items()
            if not os.path.exists(os.path.join(bundle_dir, rel)) or _sha256(os.path.join(bundle_dir, rel)) != h]


def heatmap_signature(cam: np.ndarray) -> dict:
    """Small numeric fingerprint of a heat-map, so the app can check its Grad-CAM matches."""
    cam = np.asarray(cam, dtype=np.float64)
    return {"mean": round(float(cam.mean()), 6), "max_row": int(np.unravel_index(cam.argmax(), cam.shape)[0]),
            "max_col": int(np.unravel_index(cam.argmax(), cam.shape)[1])}


def make_golden_set(bundle_dir: str, test_df: pd.DataFrame, n: int = 10, seed: int = 42) -> dict:
    """Copy n raw test mammograms into golden/inputs and record what the bundle outputs for them.
    The MII inference service must reproduce these outputs (test cases TC-08 and TC-09)."""
    import shutil
    gdir = os.path.join(bundle_dir, "golden", "inputs")
    if os.path.isdir(os.path.dirname(gdir)):
        shutil.rmtree(os.path.dirname(gdir))
    os.makedirs(gdir)
    pos = test_df[test_df.label == 1].sample(min(n // 2, int((test_df.label == 1).sum())), random_state=seed)
    neg = test_df[test_df.label == 0].sample(min(n - len(pos), int((test_df.label == 0).sum())), random_state=seed)
    pick = pd.concat([pos, neg])
    predictor = CDSSPredictor(bundle_dir)
    cases = []
    for i, r in enumerate(pick.itertuples()):
        name = f"{i + 1:02d}_{os.path.basename(r.path)}"
        shutil.copy(r.path, os.path.join(gdir, name))
        res = predictor.predict(os.path.join(gdir, name), with_heatmap=True)
        g = predictor.preprocess(os.path.join(gdir, name))
        cases.append({"file": f"inputs/{name}", "image_id": r.image_id, "true_label": int(r.label),
                      "probability_malignant": res["probability_malignant"], "risk_tier": res["risk_tier"],
                      "preprocessed_sha256": __import__("hashlib").sha256(np.ascontiguousarray(g).tobytes()).hexdigest(),
                      "heatmap": heatmap_signature(res["heatmap"])})
    golden = {"model_version": predictor.meta["version"], "cases": cases}
    with open(os.path.join(bundle_dir, "golden", "expected.json"), "w") as f:
        json.dump(golden, f, indent=1)
    return golden


def check_golden(bundle_dir: str, atol: float = 1e-4) -> pd.DataFrame:
    """Re-run the bundle on its golden inputs and compare with expected.json (what the app's parity test does)."""
    with open(os.path.join(bundle_dir, "golden", "expected.json")) as f:
        golden = json.load(f)
    predictor = CDSSPredictor(bundle_dir)
    th = predictor.meta["thresholds"]
    rows = []
    for c in golden["cases"]:
        res = predictor.predict(os.path.join(bundle_dir, "golden", c["file"]), with_heatmap=False)
        diff = abs(res["probability_malignant"] - c["probability_malignant"])
        near = min(abs(c["probability_malignant"] - th["t_low"]), abs(c["probability_malignant"] - th["t_high"])) <= atol
        rows.append({"file": c["file"], "expected": c["probability_malignant"], "got": res["probability_malignant"],
                     "abs_diff": diff, "tier_ok": res["risk_tier"] == c["risk_tier"] or near,
                     "passed": diff <= atol and (res["risk_tier"] == c["risk_tier"] or near)})
    return pd.DataFrame(rows)


def build_model_card(meta: dict, art: dict, result_dir: str, train_df: pd.DataFrame, cfg: dict) -> dict:
    """Model card (Mitchell et al., 2019) shown on the MII model-card screen (FR-25)."""
    th = meta["thresholds"]
    internal = compute_metrics(art["y_test"], art["test_prob"])
    tiers = tier_table(art["y_test"], art["test_prob"], th)
    ext = []
    p = os.path.join(result_dir, "external_validation.csv")
    if os.path.exists(p):
        ext = pd.read_csv(p).to_dict("records")
    def clean(d):
        return {k: (round(float(v), 4) if isinstance(v, (float, np.floating, int, np.integer)) and not isinstance(v, bool) else v) for k, v in d.items()}
    return {
        "name": "MII (Mammographic Implicit Insight) risk-triage model",
        "version": meta["version"],
        "intended_use": "Decision support for ordering screening mammograms by reading priority. Not a diagnosis; every case is read by a radiologist.",
        "training_data": {"dataset": meta["training_dataset"], "images": int(len(train_df)),
                          "patients": int(train_df["patient_id"].nunique()),
                          "malignant_rate": round(float(train_df["label"].mean()), 4),
                          "split": "patient-level; test patients held out (official split for CBIS-DDSM)"},
        "method": {"backbones": meta["cnn_order"], "feature_selection": "BWM-MCDM (Abellana & Lao 2023), weights >= mean",
                   "features_kept": {a: len(v) for a, v in meta["selected"].items()},
                   "classifier": "Dense 128 -> Dropout .5 -> Dense 64 -> Dropout .3 -> sigmoid",
                   "explanation": "Grad-CAM per CNN, fused by permutation contribution"},
        "thresholds": {k: round(float(v), 4) for k, v in th.items()},
        "internal_test": clean({k: v for k, v in internal.items()}),
        "triage_on_internal_test": {t: clean(r) for t, r in tiers.to_dict("index").items()},
        "external_validation": [clean(r) for r in ext],
        "limitations": [
            "Trained on digitised film (CBIS-DDSM); digital mammograms may behave differently (see external validation).",
            "Not validated on Filipino screening populations.",
            "Breast-level score only; it does not outline lesions.",
            "Heat-maps show where the CNNs looked, not proof of a finding.",
            "Research prototype; not a cleared medical device.",
        ],
        "library_versions": {k: v for k, v in library_versions().items() if k != "GPUs"},
        "created": time.strftime("%Y-%m-%d"),
    }
