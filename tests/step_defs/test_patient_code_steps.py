from pytest_bdd import parsers, scenarios, then, when

from mii.domain.validators import ValidationError, validate_patient_code

scenarios("patient_code.feature")


@when(parsers.parse('the technologist enters the patient code "{value}"'), target_fixture="entry")
def enter_code(value: str) -> dict[str, object]:
    try:
        return {"saved": validate_patient_code(value), "error": None}
    except ValidationError as exc:
        return {"saved": None, "error": str(exc)}


@then(parsers.parse('the code is saved as "{code}"'))
def saved_as(entry: dict[str, object], code: str) -> None:
    assert entry["saved"] == code


@then(parsers.parse('the code is refused with a message containing "{message}"'))
def refused(entry: dict[str, object], message: str) -> None:
    assert entry["saved"] is None
    assert message in str(entry["error"])
