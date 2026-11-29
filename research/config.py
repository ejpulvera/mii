"""
config.py -- single place to edit paths and experiment settings.

Breast Cancer Risk-Triage CDSS (IS295a, Pulvera)
Extends: Pulvera & Lao (2024), ICIIBMS, doi:10.1109/ICIIBMS62405.2024.10792816

Every notebook does `from config import CFG`. Change values here, not inside
the notebooks, so all four stages stay consistent.

Paperspace Gradient: the working directory is /notebooks and it persists between
sessions. Put datasets under /notebooks/datasets (or /storage/datasets if you use
shared storage) and keep this repository at /notebooks/BC-CDSS.
"""
import os

# ---------------------------------------------------------------------------
# 1. Paths
# ---------------------------------------------------------------------------
_DEFAULT_ROOT = "/notebooks/BC-CDSS" if os.path.isdir("/notebooks") else os.getcwd()
PROJECT_ROOT = os.environ.get("CDSS_ROOT", _DEFAULT_ROOT)

# Where the raw datasets live. Each dataset folder is described in README.md.
DATA_DIRS = {
    "MIAS":      os.environ.get("CDSS_MIAS_DIR",    "/notebooks/datasets/MINI-MIAS"),
    "CBIS-DDSM": os.environ.get("CDSS_CBIS_DIR",    "/notebooks/datasets/CBIS-DDSM"),
    "INBREAST":  os.environ.get("CDSS_INBREAST_DIR", "/notebooks/datasets/INbreast"),
    "VINDR":     os.environ.get("CDSS_VINDR_DIR",   "/notebooks/datasets/vindr-mammo"),
    "SYNTHETIC": os.path.join(PROJECT_ROOT, "synthetic_data"),
}

# CBIS-DDSM comes in two common layouts:
#   "tcia"        -> official DICOM download from The Cancer Imaging Archive (NBIA Data Retriever)
#   "kaggle-jpeg" -> JPEG conversion with csv/dicom_info.csv (Kaggle mirror)
CBIS_LAYOUT = os.environ.get("CDSS_CBIS_LAYOUT", "kaggle-jpeg")  # Kaggle JPEG mirror fits Paperspace storage; "tcia" = 163.6 GB DICOM

# Output folders (created automatically)
CACHE_DIR    = os.path.join(PROJECT_ROOT, "cache")      # pre-processed PNGs
MANIFEST_DIR = os.path.join(PROJECT_ROOT, "manifests")  # image lists + splits
MODEL_DIR    = os.path.join(PROJECT_ROOT, "models")     # fine-tuned CNNs (.h5)
FEATURE_DIR  = os.path.join(PROJECT_ROOT, "features")   # extracted features (.npy)
RESULT_DIR   = os.path.join(PROJECT_ROOT, "results")    # metrics, tables, figures
BUNDLE_DIR   = os.path.join(PROJECT_ROOT, "cdss_bundle")  # what the CDSS back end loads

# ---------------------------------------------------------------------------
# 2. Experiment settings
# ---------------------------------------------------------------------------
CFG = {
    # Which dataset trains the models, and which ones serve as external tests
    "TRAIN_DATASET": os.environ.get("CDSS_DATASET", "CBIS-DDSM"),
    "EXTERNAL_DATASETS": ["INBREAST"],      # add "VINDR" once you have PhysioNet access

    # Image pre-processing
    "IMG_SIZE": 224,                        # same as the ICIIBMS study
    "CROP_BREAST": True,                    # Otsu-based breast-region crop
    "APPLY_CLAHE": True,                    # contrast-limited adaptive histogram equalization
    "CLAHE_CLIP": 2.0,
    "CLAHE_TILE": 8,

    # Rotation augmentation (ICIIBMS used 0..352 deg in 8-deg steps = 45 copies).
    # Applied to TRAINING images only, after the patient-level split.
    "TRAIN_ANGLES": list(range(0, 360, 45)),   # 8 copies; use range(0, 360, 8) to mirror ICIIBMS
    "TEST_ANGLES": [0],

    # Splits
    "SEED": 42,
    "TEST_SIZE": 0.15,                      # used when a dataset has no official split
    "CALIB_SIZE": 0.15,                     # share of TRAINING patients held out to set triage thresholds
    "N_FOLDS": 5,                           # 5-fold CV, as in ICIIBMS

    # Stage 1 -- transfer learning (same head as ICIIBMS: Flatten -> Dense512 ReLU -> Dense1 sigmoid)
    "CNN_MODELS": ["InceptionV3", "ResNet50", "MobileNet", "VGG16",
                   "VGG19", "Xception", "DenseNet169", "EfficientNetB7"],
    "WEIGHTS": "imagenet",
    "EPOCHS": 20,
    "BATCH_SIZE": 32,                       # ICIIBMS used 128; 32 fits a 16 GB GPU with 224x224 inputs
    "LEARNING_RATE": 1e-4,                  # ICIIBMS used Adam's default 1e-3; on CBIS-DDSM that collapsed
                                            # 7 of 40 folds to constant output (dead ReLU units), so 1e-4
    "EARLY_STOP_PATIENCE": 5,               # stop when val AUC has not improved for 5 epochs; keep best epoch
    "COLLAPSE_RETRIES": 1,                  # retrain a fold once at lr/10 if it still predicts a constant
    "USE_CLASS_WEIGHT": True,               # malignant cases are the minority class
    "SAVE_FORMAT": "h5",                    # same as ICIIBMS (.h5)

    # Stage 2 -- feature selection
    "MI_THRESHOLD": 0.01,                   # ICIIBMS value (Jafari & Karami used 0.02)
    "BWM_FORMULATION": "iciibms",           # "iciibms" = Abellana & Lao (2023) as implemented in ICIIBMS (default)
                                            # "linear"  = Rezaei (2016) linear BWM on |r| (sensitivity analysis)
    "BWM_THRESHOLD": "mean",                # keep features whose weight >= mean weight (ICIIBMS)

    # Stage 3 -- neural-network classifier on concatenated features (same as ICIIBMS)
    "NN_EPOCHS": 20,
    "NN_BATCH_SIZE": 128,

    # Stage 4 -- triage thresholds chosen on out-of-fold predictions
    "TRIAGE_TARGET_SENSITIVITY": 0.95,      # 'Low' tier must miss <= 5% of cancers
    "TRIAGE_TARGET_SPECIFICITY": 0.90,      # 'High' tier must have <= 10% false alarms

    # VinDr-Mammo has BI-RADS (not pathology). BI-RADS 3 handling: "exclude" or "benign"
    "VINDR_BIRADS3": "exclude",

    # Stage 5 -- packaging the final model for the MII app (notebook 04)
    "MODEL_VERSION": "mii-cbis-1.0",        # shown in the app, stored with every result
    "GOLDEN_N": 10,                          # reference images whose outputs the app must reproduce
    "GOLDEN_ATOL": 1e-4,                     # allowed probability difference (GPU training vs CPU serving)
}

# ---------------------------------------------------------------------------
# 3. Smoke-test mode (tiny synthetic run that checks the code end to end)
#     Set CDSS_SMOKE=1 before launching Jupyter, or flip it here.
# ---------------------------------------------------------------------------
SMOKE = os.environ.get("CDSS_SMOKE", "0") == "1"
if SMOKE:
    CFG.update({
        "TRAIN_DATASET": "SYNTHETIC",
        "EXTERNAL_DATASETS": [],
        "IMG_SIZE": 96,
        "TRAIN_ANGLES": [0, 90],
        "N_FOLDS": 2,
        "CNN_MODELS": ["MobileNet", "VGG16", "ResNet50"],
        "WEIGHTS": None,                    # no download needed
        "EPOCHS": 1,
        "BATCH_SIZE": 16,
        "NN_EPOCHS": 3,
        "MODEL_VERSION": "mii-dev-synthetic",   # stand-in bundle for building the app; never for real use
        "GOLDEN_N": 4,
    })

for _d in (CACHE_DIR, MANIFEST_DIR, MODEL_DIR, FEATURE_DIR, RESULT_DIR, BUNDLE_DIR):
    os.makedirs(_d, exist_ok=True)
