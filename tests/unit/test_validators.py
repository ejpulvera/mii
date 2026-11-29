import pytest

from mii.domain.validators import MAX_UPLOAD_BYTES, ValidationError, validate_patient_code, validate_upload


def test_valid_code_is_normalised() -> None:
    assert validate_patient_code(" pt-2026-0187 ") == "PT-2026-0187"


@pytest.mark.parametrize(
    ("value", "message"),
    [("Maria Santos", "looks like a name"), ("12-345678901-2", "PhilHealth"), ("PT-26-187", "format PT-YYYY-NNNN")],
)
def test_rejected_codes_explain_the_fix(value: str, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        validate_patient_code(value)


def test_upload_limits() -> None:
    validate_upload(MAX_UPLOAD_BYTES, "image/png")
    with pytest.raises(ValidationError, match="larger than 50 MB"):
        validate_upload(MAX_UPLOAD_BYTES + 1, "image/png")
    with pytest.raises(ValidationError, match="not DICOM, PNG or JPEG"):
        validate_upload(10, "application/pdf")
    with pytest.raises(ValidationError, match="empty"):
        validate_upload(0, "image/jpeg")
