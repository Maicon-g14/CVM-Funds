import pytest


@pytest.fixture
def local_settings(tmp_path, monkeypatch):
    """Load settings with test values and redirect storage to a temporary directory."""
    monkeypatch.setenv("STORAGE__ROOT", str(tmp_path / "data"))
    monkeypatch.setenv("CVM__BASE_URL", "https://example.invalid")
    monkeypatch.setenv("PIPELINE__WORKERS", "1")
    monkeypatch.setenv("PIPELINE__RESTATEMENT_PERIOD", "12")
    monkeypatch.setenv("NOTIFY__WEBHOOK_URL", "https://example.invalid")
    monkeypatch.setenv("NOTIFY__NOTIFY_ON_SUCCESS", "false")
    monkeypatch.setenv("DB__NAME", "test")
    monkeypatch.setenv("DB__USER", "test")
    monkeypatch.setenv("DB__PASSWORD", "test")
    from cvm_funds.settings import settings

    monkeypatch.setattr(settings.storage, "root", tmp_path / "data")
