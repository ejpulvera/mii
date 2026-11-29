from mii.settings import Settings


def test_settings_read_environment(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("MII_SESSION_IDLE_MINUTES", "15")
    monkeypatch.setenv("MII_ENVIRONMENT", "ci")
    s = Settings()
    assert s.session_idle_minutes == 15 and s.environment == "ci"


def test_heroku_database_url(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("MII_DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@host:5432/db")
    assert Settings(_env_file=None).database_url == "postgresql://u:p@host:5432/db"
