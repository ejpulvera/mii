"""Account creation rules, unlock and the administrator command line."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine

from mii import cli
from mii.db.session import session_scope
from mii.services.auth import AccountError, authenticate, create_user, find_user, get_user, unlock_user

GOOD = "correct horse battery"


@pytest.mark.usefixtures("db")
@pytest.mark.parametrize(
    ("email", "name", "role", "password", "message"),
    [
        ("not-an-email", "A", "radiologist", GOOD, "valid e-mail"),
        ("a@clinic.example", " ", "radiologist", GOOD, "name"),
        ("a@clinic.example", "A", "superuser", GOOD, "Role must be"),
        ("a@clinic.example", "A", "radiologist", "short", "at least 12"),
    ],
)
def test_create_user_rejects_bad_input(email: str, name: str, role: str, password: str, message: str) -> None:
    with pytest.raises(AccountError, match=message), session_scope() as s:
        create_user(s, email=email, full_name=name, role=role, password=password)


@pytest.mark.usefixtures("db")
def test_duplicate_email_is_rejected() -> None:
    with session_scope() as s:
        create_user(s, email="a@clinic.example", full_name="A", role="radiologist", password=GOOD)
    with pytest.raises(AccountError, match="already exists"), session_scope() as s:
        create_user(s, email="A@Clinic.Example", full_name="B", role="technologist", password=GOOD)


@pytest.mark.usefixtures("db")
def test_unlock_unknown_account() -> None:
    with pytest.raises(AccountError, match="No account"), session_scope() as s:
        unlock_user(s, "nobody@clinic.example")


@pytest.mark.usefixtures("db")
def test_get_user_with_a_bad_id() -> None:
    with session_scope() as s:
        assert get_user(s, "not-a-uuid") is None


def test_cli_creates_and_unlocks(
    db: Engine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MII_NEW_PASSWORD", GOOD)
    assert (
        cli.main(["create-user", "--email", "admin@clinic.example", "--name", "Admin", "--role", "administrator"]) == 0
    )
    assert "Created admin@clinic.example" in capsys.readouterr().out
    for _ in range(5):
        with session_scope() as s:
            authenticate(s, "admin@clinic.example", "wrong password!")
    assert cli.main(["unlock-user", "--email", "admin@clinic.example"]) == 0
    with session_scope() as s:
        user = find_user(s, "admin@clinic.example")
        assert user is not None and user.locked_at is None
    assert cli.main(["unlock-user", "--email", "nobody@clinic.example"]) == 1


def test_cli_init_db(db: Engine, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["init-db"]) == 0
    assert "Tables created" in capsys.readouterr().out
