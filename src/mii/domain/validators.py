"""Input validators for pseudonymised case registration (FR-04, NFR-04)."""

from __future__ import annotations

import re

PATIENT_CODE = re.compile(r"^PT-(20\d{2})-(\d{4})$")
# PhilHealth Identification Numbers are 12 digits, often written 2-9-1 (e.g. 12-345678901-2).
PHILHEALTH_LIKE = re.compile(r"\b\d{2}[- ]?\d{9}[- ]?\d\b")
NAME_LIKE = re.compile(r"^[A-Za-zÀ-ÿ.'-]+(?:[ ,]+[A-Za-zÀ-ÿ.'-]+)+$")

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
ALLOWED_TYPES = {"application/dicom", "image/png", "image/jpeg"}


class ValidationError(ValueError):
    """Raised with a message that states the problem and the fix (style guide rule 12)."""


def validate_patient_code(code: str) -> str:
    code = code.strip().upper()
    if PHILHEALTH_LIKE.search(code):
        raise ValidationError("This looks like a PhilHealth number. Use the pseudonymised code instead.")
    if NAME_LIKE.match(code) and not code.startswith("PT-"):
        raise ValidationError("This looks like a name. Use the pseudonymised code instead.")
    if not PATIENT_CODE.match(code):
        raise ValidationError("Use the format PT-YYYY-NNNN, for example PT-2026-0187.")
    return code


def validate_upload(size_bytes: int, content_type: str) -> None:
    if content_type not in ALLOWED_TYPES:
        raise ValidationError("Upload failed: file is not DICOM, PNG or JPEG.")
    if size_bytes > MAX_UPLOAD_BYTES:
        raise ValidationError("Upload failed: file is larger than 50 MB.")
    if size_bytes <= 0:
        raise ValidationError("Upload failed: the file is empty.")
