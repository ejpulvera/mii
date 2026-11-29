"""Open an uploaded mammogram, read what the quality check needs, and remove patient identifiers from DICOM.

PNG and JPEG are stored byte-for-byte (re-encoding a JPEG would change the pixels the model sees).
"""

from __future__ import annotations

import io
from typing import Any

from PIL import Image

from mii.domain.images import FileKind, Probe

Image.MAX_IMAGE_PIXELS = 200_000_000  # full-field mammograms are large; this still stops decompression bombs

# DICOM PS3.15 Basic Application Confidentiality Profile: the person-identifying attributes a mammogram carries.
IDENTIFYING_TAGS = (
    "PatientName", "PatientID", "IssuerOfPatientID", "OtherPatientIDs", "OtherPatientIDsSequence", "OtherPatientNames",
    "PatientBirthDate", "PatientBirthTime", "PatientAddress", "PatientTelephoneNumbers", "PatientMotherBirthName",
    "MedicalRecordLocator", "PatientComments", "AdditionalPatientHistory", "EthnicGroup", "Occupation",
    "MilitaryRank", "BranchOfService", "PatientInsurancePlanCodeSequence", "AccessionNumber", "StudyID",
    "InstitutionName", "InstitutionAddress", "InstitutionalDepartmentName", "StationName", "DeviceSerialNumber",
    "ReferringPhysicianName", "ReferringPhysicianAddress", "ReferringPhysicianTelephoneNumbers",
    "PerformingPhysicianName", "OperatorsName", "PhysiciansOfRecord", "NameOfPhysiciansReadingStudy",
    "RequestingPhysician", "RequestAttributesSequence",
)  # fmt: skip


def _tag(ds: Any, *names: str) -> str | None:
    for n in names:
        v = str(ds.get(n, "") or "").strip()
        if v:
            return v
    return None


def deidentify_dicom(data: bytes) -> bytes:
    import pydicom

    ds = pydicom.dcmread(io.BytesIO(data))
    ds.remove_private_tags()
    for name in IDENTIFYING_TAGS:
        if name in ds:
            delattr(ds, name)
    ds.PatientIdentityRemoved = "YES"
    ds.DeidentificationMethod = "MII: PS3.15 basic profile subset, private tags removed"
    out = io.BytesIO()
    ds.save_as(out, enforce_file_format=True)
    return out.getvalue()


def probe(data: bytes, kind: FileKind) -> Probe:
    """Open the image fully (a truncated or corrupt file fails here) and report its size and tags."""
    try:
        if kind is FileKind.DICOM:
            import pydicom

            ds = pydicom.dcmread(io.BytesIO(data))
            pixels = ds.pixel_array  # decodes: proves the image data is usable
            height, width = int(pixels.shape[-2]), int(pixels.shape[-1])
            return Probe(
                True, width, height,
                laterality=_tag(ds, "ImageLaterality", "Laterality"),
                view=_tag(ds, "ViewPosition"),
                burned_in_text=str(ds.get("BurnedInAnnotation", "")).upper() == "YES",
            )  # fmt: skip
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            return Probe(True, img.width, img.height)
    except Exception:  # any decoder error means the file can't be used
        return Probe(False)
