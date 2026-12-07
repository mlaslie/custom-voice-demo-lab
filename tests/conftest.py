import pytest


@pytest.fixture(autouse=True)
def no_keychain(tmp_path, monkeypatch):
    """Tests never read or write the real OS keychain, ~/.demolab, or ambient cloud env vars."""
    from demolab import config, store

    isolated = tmp_path / "_demolab_home"
    monkeypatch.setenv("DEMOLAB_HOME", str(isolated))
    monkeypatch.setattr(config, "HOME", isolated)
    monkeypatch.setattr(config, "SETTINGS", isolated / "settings.json")
    monkeypatch.setattr(store, "ROOT", isolated / "projects")

    def blocked():
        raise RuntimeError("keychain disabled in tests")
    monkeypatch.setattr(config, "_kr", blocked)
    for var in (
        "GOOGLE_GENAI_USE_VERTEXAI",
        "GOOGLE_CLOUD_PROJECT",
        "GOOGLE_CLOUD_LOCATION",
        "GOOGLE_CLOUD_REGION",
        "DEMOLAB_VOICE",
        "DEMOLAB_FAKE_NO_ADC",
    ):
        monkeypatch.delenv(var, raising=False)
