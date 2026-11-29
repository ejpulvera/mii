"""Mammogram intake rules (FR-05, FR-06): file type by content, views per breast, quality check, readiness.

Pure Python: the web layer decodes the image and passes in what it found.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MIN_SHORT_SIDE = 896  # the model's canvas is 1152 x 896; smaller images lose detail


class Laterality(StrEnum):
    RIGHT = "R"
    LEFT = "L"


class View(StrEnum):
    CC = "CC"
    MLO = "MLO"


class FileKind(StrEnum):
    DICOM = "dicom"
    PNG = "png"
    JPEG = "jpeg"


SLOTS: list[tuple[Laterality, View]] = [
    (Laterality.RIGHT, View.CC),
    (Laterality.LEFT, View.CC),
    (Laterality.RIGHT, View.MLO),
    (Laterality.LEFT, View.MLO),
]


def slot_label(laterality: Laterality | str, view: View | str) -> str:
    return f"{Laterality(laterality).value}-{View(view).value}"


def sniff(data: bytes) -> FileKind | None:
    """File type from the bytes themselves, never from the file name or the browser's claim."""
    if len(data) >= 132 and data[128:132] == b"DICM":
        return FileKind.DICOM
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return FileKind.PNG
    if data.startswith(b"\xff\xd8\xff"):
        return FileKind.JPEG
    return None


class IntakeError(ValueError):
    """The file is refused before it is stored. The message says what to do (style guide rule 12)."""


def check_upload(size_bytes: int, kind: FileKind | None) -> FileKind:
    """FR-05: DICOM, PNG or JPEG up to 50 MB; everything else is refused with a message."""
    if size_bytes <= 0:
        raise IntakeError("Upload failed: the file is empty.")
    if size_bytes > MAX_UPLOAD_BYTES:
        raise IntakeError("Upload failed: the file is larger than 50 MB.")
    if kind is None:
        raise IntakeError("Upload failed: the file is not DICOM, PNG or JPEG.")
    return kind


@dataclass(frozen=True)
class Probe:
    """What the web layer found when it opened the file."""

    readable: bool
    width: int = 0
    height: int = 0
    laterality: str | None = None  # from DICOM tags, if present
    view: str | None = None
    burned_in_text: bool = False  # DICOM BurnedInAnnotation = YES: names may be printed on the image


@dataclass(frozen=True)
class QualityResult:
    passed: bool
    problems: tuple[str, ...] = ()

    @property
    def message(self) -> str:
        return " ".join(self.problems) if self.problems else "Passed the quality check."


def quality_check(probe: Probe, laterality: Laterality, view: View) -> QualityResult:
    """FR-06: readable, at least 896 px on the short side, no burned-in text, tags agree with the slot."""
    problems: list[str] = []
    if not probe.readable:
        return QualityResult(False, ("The image could not be opened. Export it again and re-upload.",))
    if min(probe.width, probe.height) < MIN_SHORT_SIDE:
        problems.append(
            f"The image is {probe.width} x {probe.height} px; the short side must be at least {MIN_SHORT_SIDE} px. "
            "Upload the full-resolution image."
        )
    if probe.burned_in_text:
        problems.append("The file says text is burned into the image, which can show names. Use an image without it.")
    if probe.laterality and probe.laterality.upper() != laterality.value:
        problems.append(f"The file is tagged {probe.laterality.upper()} but was put in a {laterality.value} slot.")
    if probe.view and probe.view.upper() != view.value:
        problems.append(f"The file is tagged {probe.view.upper()} but was put in a {view.value} slot.")
    return QualityResult(not problems, tuple(problems))


@dataclass(frozen=True)
class SlotImage:
    laterality: Laterality
    view: View
    passed: bool


@dataclass(frozen=True)
class Readiness:
    ready: bool
    breasts: dict[Laterality, str] = field(default_factory=dict)  # "two views" | "one view" | "no images"
    reasons: tuple[str, ...] = ()


def readiness(images: Iterable[SlotImage]) -> Readiness:
    """A case can be analysed when it has at least one image and every image passed the check (FR-06).

    A breast with only one view is accepted and flagged "one view" (FR-05). Slots make more than two views per
    breast, or two of the same view, impossible.
    """
    imgs = list(images)
    breasts: dict[Laterality, str] = {}
    for lat in Laterality:
        n = sum(1 for i in imgs if i.laterality == lat)
        breasts[lat] = {0: "no images", 1: "one view"}.get(n, "two views")
    reasons: list[str] = []
    if not imgs:
        reasons.append("Upload at least one mammogram.")
    failed = [slot_label(i.laterality, i.view) for i in imgs if not i.passed]
    if failed:
        reasons.append(f"Fix or replace: {', '.join(failed)}.")
    return Readiness(not reasons, breasts, tuple(reasons))
