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


@pytest.mark.parametrize(("year", "ok"), [(1899, False), (1900, True), (2008, True), (2009, False)])
def test_birth_year_range(year: int, ok: bool) -> None:
    from mii.domain.validators import validate_birth_year

    if ok:
        assert validate_birth_year(year, 2026) == year
    else:
        with pytest.raises(ValidationError):
            validate_birth_year(year, 2026)


def test_facility_rules() -> None:
    from mii.domain.validators import validate_facility

    assert validate_facility("  Cebu   screening site 2 ") == "Cebu screening site 2"
    for bad in ["", "x" * 121, "Clinic 12-345678901-2"]:
        with pytest.raises(ValidationError):
            validate_facility(bad)


def test_age_group() -> None:
    from mii.domain.validators import age_group

    assert age_group(1970, 2026) == "50–59"
