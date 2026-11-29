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


MIN_BIRTH_YEAR = 1900
SCREENING_MIN_AGE = 18


def validate_birth_year(year: int, exam_year: int) -> int:
    """NFR-04: birth year only, never a full date of birth."""
    if not MIN_BIRTH_YEAR <= year <= exam_year - SCREENING_MIN_AGE:
        raise ValidationError(f"Enter a birth year between {MIN_BIRTH_YEAR} and {exam_year - SCREENING_MIN_AGE}.")
    return year


def validate_facility(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise ValidationError("Enter the referring clinic or screening site.")
    if len(name) > 120:
        raise ValidationError("Use at most 120 characters for the clinic name.")
    if PHILHEALTH_LIKE.search(name):
        raise ValidationError("This looks like a PhilHealth number. Enter the clinic name only.")
    return name


def age_group(birth_year: int, exam_year: int) -> str:
    """Ten-year band shown on screens instead of the birth year (W3 shows 'Age group')."""
    age = exam_year - birth_year
    low = (age // 10) * 10
    return f"{low}–{low + 9}"
