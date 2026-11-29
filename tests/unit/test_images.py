"""TC-05 / TC-06 rules without a database: file types, the 50 MB limit, the quality check, readiness."""

import pytest

from mii.domain.images import (
    MAX_UPLOAD_BYTES,
    FileKind,
    IntakeError,
    Laterality,
    Probe,
    SlotImage,
    View,
    check_upload,
    quality_check,
    readiness,
    sniff,
)

R, L, CC, MLO = Laterality.RIGHT, Laterality.LEFT, View.CC, View.MLO


@pytest.mark.parametrize(
    ("data", "kind"),
    [
        (b"\0" * 128 + b"DICM" + b"\0" * 8, FileKind.DICOM),
        (b"\x89PNG\r\n\x1a\n" + b"\0" * 8, FileKind.PNG),
        (b"\xff\xd8\xff\xe0" + b"\0" * 8, FileKind.JPEG),
        (b"%PDF-1.7", None),
        (b"GIF89a", None),
        (b"", None),
    ],
)
def test_sniff_reads_the_bytes(data: bytes, kind: FileKind | None) -> None:
    assert sniff(data) == kind


def test_exactly_50_mb_is_accepted() -> None:
    assert check_upload(MAX_UPLOAD_BYTES, FileKind.PNG) is FileKind.PNG


@pytest.mark.parametrize(
    ("size", "kind", "message"),
    [
        (MAX_UPLOAD_BYTES + 1, FileKind.PNG, "larger than 50 MB"),
        (0, FileKind.PNG, "empty"),
        (1000, None, "not DICOM, PNG or JPEG"),
    ],
)
def test_refused_uploads_say_why(size: int, kind: FileKind | None, message: str) -> None:
    with pytest.raises(IntakeError, match=message):
        check_upload(size, kind)


def test_quality_passes_a_good_image() -> None:
    assert quality_check(Probe(True, 896, 1152), R, CC).passed


@pytest.mark.parametrize(
    ("probe", "message"),
    [
        (Probe(False), "could not be opened"),
        (Probe(True, 895, 1152), "at least 896"),
        (Probe(True, 896, 1152, laterality="L"), "tagged L"),
        (Probe(True, 896, 1152, view="MLO"), "tagged MLO"),
        (Probe(True, 896, 1152, burned_in_text=True), "burned into the image"),
    ],
)
def test_quality_failures(probe: Probe, message: str) -> None:
    result = quality_check(probe, R, CC)
    assert not result.passed and message in result.message


def test_readiness_one_view_is_flagged_but_allowed() -> None:
    r = readiness([SlotImage(R, CC, True), SlotImage(R, MLO, True), SlotImage(L, CC, True)])
    assert r.ready and r.breasts == {R: "two views", L: "one view"}


def test_readiness_blocks_failed_and_empty() -> None:
    assert not readiness([]).ready
    r = readiness([SlotImage(R, CC, True), SlotImage(L, MLO, False)])
    assert not r.ready and "L-MLO" in r.reasons[0]
